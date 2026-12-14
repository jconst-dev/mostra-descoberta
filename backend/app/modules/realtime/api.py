"""Server-Sent Events: one-way notifications per event, resumable with ``Last-Event-ID``.

The source is the ``feed_items`` table (persisted), so several server processes and restarts
are fine: a client that reconnects receives what it missed. Clients then refetch the data they
show (payloads only carry ids/topics, never credentials or personal data).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_, select
from starlette.concurrency import run_in_threadpool

from app.database.models import Audience, FeedItem, Role, SessionKind
from app.database.session import get_db, get_sessionmaker
from app.modules.auth.deps import SESSION_COOKIE, current_principal
from app.modules.auth.principal import Principal
from app.modules.auth.service import load_principal
from app.modules.events.service import get_event

router = APIRouter(prefix="/events/{event_id}", tags=["realtime"])

POLL_SECONDS = 1.0
HEARTBEAT_SECONDS = 15.0
RECHECK_SESSION_SECONDS = 30.0


def audience_filter(principal: Principal, event_id: int):
    if principal.kind is SessionKind.VISITOR:
        assert principal.passport is not None
        p = principal.passport
        school = (
            and_(
                FeedItem.audience == Audience.SCHOOL,
                FeedItem.school_id == p.school_id,
                or_(FeedItem.class_id.is_(None), FeedItem.class_id == p.class_id),
            )
            if p.school_id
            else None
        )
        # 'ALL' items about a school (alerts) only reach visitors of that school.
        all_items = and_(
            FeedItem.audience == Audience.ALL,
            or_(
                FeedItem.school_id.is_(None),
                and_(
                    FeedItem.school_id == p.school_id, or_(FeedItem.class_id.is_(None), FeedItem.class_id == p.class_id)
                ),
            ),
        )
        conds = [all_items, FeedItem.audience == Audience.VISITORS]
        if school is not None:
            conds.append(school)
        return or_(*conds)
    if principal.kind is SessionKind.TEAM:
        assert principal.project is not None
        return or_(FeedItem.audience.in_([Audience.ALL, Audience.TEAMS]), FeedItem.project_id == principal.project.id)
    if principal.has_role(event_id, Role.ORGANIZER, Role.ATTENDANT):
        return FeedItem.audience.in_([Audience.ALL, Audience.STAFF, Audience.TEAMS])
    own = list(principal.team_projects.get(event_id, set()))
    return or_(FeedItem.audience.in_([Audience.ALL, Audience.TEAMS]), FeedItem.project_id.in_(own))


def _fetch(event_id: int, after: int, flt) -> list[FeedItem]:
    with get_sessionmaker()() as db:
        q = (
            select(FeedItem)
            .where(FeedItem.event_id == event_id, FeedItem.id > after, flt)
            .order_by(FeedItem.id)
            .limit(200)
        )
        return list(db.scalars(q))


def _latest(event_id: int) -> int:
    with get_sessionmaker()() as db:
        return db.scalar(select(func.max(FeedItem.id)).where(FeedItem.event_id == event_id)) or 0


def _still_valid(token: str) -> bool:
    with get_sessionmaker()() as db:
        return load_principal(db, token) is not None


@router.get("/stream")
async def stream(
    event_id: int,
    request: Request,
    last_event_id: str | None = Header(default=None),
    after: int | None = Query(default=None, ge=0),
    max_seconds: int = Query(default=1800, ge=1, le=3600),
    db=Depends(get_db),
    principal: Principal = Depends(current_principal),
) -> StreamingResponse:
    get_event(db, principal, event_id)
    flt = audience_filter(principal, event_id)
    token = request.cookies.get(SESSION_COOKIE, "")
    db.close()  # do not hold a pooled connection for the whole stream
    if after is not None:
        cursor = after
    elif last_event_id is not None and last_event_id.isdigit():
        cursor = int(last_event_id)
    else:
        cursor = await run_in_threadpool(_latest, event_id)  # fresh client: only new items

    async def events() -> AsyncIterator[str]:
        nonlocal cursor
        loop = asyncio.get_running_loop()
        start = last_beat = last_check = loop.time()
        yield f"retry: 3000\nevent: ready\nid: {cursor}\ndata: {{}}\n\n"
        while loop.time() - start < max_seconds:
            if await request.is_disconnected():
                return
            items = await run_in_threadpool(_fetch, event_id, cursor, flt)
            for it in items:
                cursor = it.id
                data = json.dumps({"topic": it.topic, **it.payload}, ensure_ascii=False)
                yield f"id: {it.id}\nevent: {it.topic}\ndata: {data}\n\n"
            now = loop.time()
            if now - last_check >= RECHECK_SESSION_SECONDS:
                last_check = now
                if not await run_in_threadpool(_still_valid, token):
                    yield "event: session-ended\ndata: {}\n\n"
                    return
            if now - last_beat >= HEARTBEAT_SECONDS:
                last_beat = now
                yield ": heartbeat\n\n"
            await asyncio.sleep(POLL_SECONDS)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
    )
