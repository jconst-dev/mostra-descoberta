"""Passport endpoints: staff (issue, reserve, deliver, revoke) and visitor (activate, progress)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import Settings
from app.database.models import (
    Event,
    Passport,
    PassportReservation,
    PassportStatus,
    RaffleDraw,
    School,
    SchoolClass,
)
from app.database.session import get_db
from app.modules.auth.deps import (
    client_ip,
    current_user,
    current_visitor,
    optional_principal,
    set_session_cookies,
    settings_dep,
)
from app.modules.auth.principal import ORGANIZER, STAFF, Principal
from app.modules.auth.service import revoke_session
from app.modules.evaluations.service import active_alerts_for
from app.modules.events.service import get_event, require_editable
from app.modules.gamification.service import badges_for
from app.modules.passports import service

router = APIRouter(prefix="/events/{event_id}/passports", tags=["passports"])
visitor_router = APIRouter(prefix="/visitor", tags=["visitor"])


class PassportOut(BaseModel):
    id: int
    code: str
    status: PassportStatus
    school_id: int | None
    class_id: int | None
    created_at: datetime
    delivered_at: datetime | None
    activated_at: datetime | None
    revoked_at: datetime | None
    reserved_until: datetime | None = None
    reserved_by_me: bool = False

    @classmethod
    def of(cls, p: Passport, res: PassportReservation | None = None, me: Principal | None = None) -> PassportOut:
        return cls(
            id=p.id,
            code=p.code,
            status=p.status,
            school_id=p.school_id,
            class_id=p.class_id,
            created_at=p.created_at,
            delivered_at=p.delivered_at,
            activated_at=p.activated_at,
            revoked_at=p.revoked_at,
            reserved_until=res.expires_at if res else None,
            reserved_by_me=bool(res and me and res.holder_session_id == me.session.id),
        )


class PassportPage(BaseModel):
    items: list[PassportOut]
    total: int
    limit: int
    offset: int


class IssueIn(BaseModel):
    quantity: int = Field(ge=1, le=service.MAX_BATCH)


class ProfileIn(BaseModel):
    school_id: int | None = None
    class_id: int | None = None


class RevokeIn(BaseModel):
    reason: str = Field(default="", max_length=200)


def _staff_event(db: Session, p: Principal, event_id: int) -> Event:
    return get_event(db, p, event_id, *STAFF)


@router.get("", response_model=PassportPage)
def list_passports(
    event_id: int,
    status: PassportStatus | None = None,
    school_id: int | None = None,
    reserved: bool | None = None,
    q: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
) -> PassportPage:
    _staff_event(db, p, event_id)
    rows, total = service.list_passports(
        db, event_id, status=status, school_id=school_id, reserved=reserved, q=q, limit=limit, offset=offset
    )
    return PassportPage(items=[PassportOut.of(x, r, p) for x, r in rows], total=total, limit=limit, offset=offset)


@router.post("", response_model=list[PassportOut], status_code=201)
def issue(
    event_id: int, body: IssueIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> list[PassportOut]:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    out = service.issue(db, p, e, body.quantity)
    db.commit()
    return [PassportOut.of(x) for x in out]


@router.post("/next", response_model=PassportOut)
def reserve_next(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> PassportOut:
    e = _staff_event(db, p, event_id)
    passport, res = service.reserve_next(db, p, e)
    db.commit()
    return PassportOut.of(passport, res, p)


@router.get("/by-code/{code}", response_model=PassportOut)
def by_code(
    event_id: int, code: str, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> PassportOut:
    """Operational recovery: staff look a card up by its code (no personal data involved)."""
    _staff_event(db, p, event_id)
    x = service.find_by_code(db, event_id, code)
    return PassportOut.of(x, service.active_reservation(db, x.id), p)


@router.post("/{passport_id}/reservation", response_model=PassportOut)
def reserve(
    event_id: int, passport_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> PassportOut:
    _staff_event(db, p, event_id)
    x = service.get(db, event_id, passport_id)
    res = service.reserve(db, p, x)
    db.commit()
    return PassportOut.of(x, res, p)


@router.delete("/{passport_id}/reservation", status_code=204)
def release(
    event_id: int, passport_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> Response:
    _staff_event(db, p, event_id)
    service.release(db, p, service.get(db, event_id, passport_id))
    db.commit()
    return Response(status_code=204)


@router.post("/{passport_id}/delivery", response_model=PassportOut)
def deliver(
    event_id: int,
    passport_id: int,
    body: ProfileIn,
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
) -> PassportOut:
    _staff_event(db, p, event_id)
    x = service.deliver(db, p, service.get(db, event_id, passport_id), body.school_id, body.class_id)
    db.commit()
    return PassportOut.of(x)


@router.put("/{passport_id}/profile", response_model=PassportOut)
def set_profile(
    event_id: int,
    passport_id: int,
    body: ProfileIn,
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
) -> PassportOut:
    _staff_event(db, p, event_id)
    x = service.set_profile(db, p, service.get(db, event_id, passport_id), body.school_id, body.class_id)
    db.commit()
    return PassportOut.of(x)


@router.post("/{passport_id}/revocation", response_model=PassportOut)
def revoke(
    event_id: int, passport_id: int, body: RevokeIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> PassportOut:
    get_event(db, p, event_id, *ORGANIZER)
    x = service.revoke(db, p, service.get(db, event_id, passport_id, lock=True), body.reason)
    db.commit()
    return PassportOut.of(x)


# ============================================================================ visitor
class ActivateIn(BaseModel):
    code: str = Field(min_length=3, max_length=20)


class BadgeOut(BaseModel):
    key: str
    icon: str
    name: str
    description: str
    is_main: bool
    earned: bool
    earned_at: datetime | None


class AlertOut(BaseModel):
    id: int
    message: str
    created_at: datetime


class RecordOut(BaseModel):
    project_id: int
    project_code: str
    title: str
    scores: list[int]
    total: int
    created_at: datetime


class PrizeOut(BaseModel):
    id: int
    prize: str
    pickup: str
    created_at: datetime
    claimed_at: datetime | None


class ProgressOut(BaseModel):
    code: str
    event_id: int
    event_name: str
    event_status: str
    status: PassportStatus
    school: str | None
    school_class: str | None
    activated_at: datetime | None
    signatures: int
    goal: int
    completed: bool
    paused: bool
    alerts: list[AlertOut]
    badges: list[BadgeOut]
    badges_earned: int
    records: list[RecordOut]
    prizes: list[PrizeOut]


def progress(db: Session, passport: Passport) -> ProgressOut:
    from app.database.models import Evaluation, EvaluatorKind, Project

    event = db.get(Event, passport.event_id)
    assert event is not None
    school = db.get(School, passport.school_id) if passport.school_id else None
    klass = db.get(SchoolClass, passport.class_id) if passport.class_id else None
    alerts = active_alerts_for(db, event.id, passport.school_id, passport.class_id)
    evs = db.execute(
        select(Evaluation, Project)
        .join(Project, Project.id == Evaluation.project_id)
        .where(Evaluation.passport_id == passport.id, Evaluation.evaluator_kind == EvaluatorKind.VISITOR)
        .order_by(Evaluation.id)
        .options(selectinload(Evaluation.scores))
    )
    records = [
        RecordOut(
            project_id=pr.id,
            project_code=pr.code,
            title=pr.title,
            scores=[s.score for s in ev.scores],
            total=ev.total,
            created_at=ev.created_at,
        )
        for ev, pr in evs
    ]
    badges = [
        BadgeOut(
            key=d.key,
            icon=d.icon,
            name=d.name,
            description=d.description,
            is_main=d.is_main,
            earned=a is not None,
            earned_at=a.awarded_at if a else None,
        )
        for d, a in badges_for(db, event.id, passport.id)
    ]
    prizes = db.scalars(select(RaffleDraw).where(RaffleDraw.winner_passport_id == passport.id).order_by(RaffleDraw.id))
    n = len({r.project_id for r in records})
    return ProgressOut(
        code=passport.code,
        event_id=event.id,
        event_name=event.name,
        event_status=event.status.value,
        status=passport.status,
        school=school.name if school else None,
        school_class=klass.name if klass else None,
        activated_at=passport.activated_at,
        signatures=n,
        goal=event.challenge_goal,
        completed=n >= event.challenge_goal,
        paused=bool(alerts),
        alerts=[AlertOut(id=a.id, message=a.message, created_at=a.created_at) for a in alerts],
        badges=badges,
        badges_earned=sum(b.earned for b in badges),
        records=records,
        prizes=[
            PrizeOut(id=r.id, prize=r.prize, pickup=r.pickup, created_at=r.created_at, claimed_at=r.claimed_at)
            for r in prizes
        ],
    )


@visitor_router.post("/session", response_model=ProgressOut)
def activate(
    body: ActivateIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
    previous: Principal | None = Depends(optional_principal),
) -> ProgressOut:
    """Scan/typing of the card: activates it (first time) and opens a visitor session.
    The code travels in the body, never in the URL."""
    if previous is not None:
        revoke_session(db, previous.session)
    passport, issued = service.activate(db, settings, body.code, client_ip(request))
    db.commit()
    set_session_cookies(response, issued, settings)
    return progress(db, passport)


@visitor_router.get("/me", response_model=ProgressOut)
def me(db: Session = Depends(get_db), v: Principal = Depends(current_visitor)) -> ProgressOut:
    assert v.passport is not None
    return progress(db, v.passport)
