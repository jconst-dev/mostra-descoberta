"""Persistent notification center with audience routing, expiry and read receipts."""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy import and_, false, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.core.errors import AppError, NotFound
from app.database.models import (
    Audience,
    Event,
    Notification,
    NotificationRead,
    Role,
    SessionKind,
)
from app.modules import audit, feed
from app.modules.auth.principal import Principal

# Passport codes, team tokens and 8-char stand tokens must never be broadcast.
_CREDENTIAL = re.compile(r"\bMD-[A-Z0-9]{5,}\b|\bEQ-[A-Z0-9]{6,}\b", re.IGNORECASE)


def create(
    db: Session,
    actor: Principal,
    event: Event,
    audience: Audience,
    title: str,
    body: str,
    school_id: int | None = None,
    class_id: int | None = None,
    expires_at: datetime | None = None,
) -> Notification:
    if _CREDENTIAL.search(title) or _CREDENTIAL.search(body):
        raise AppError("credential_in_message", "A mensagem parece conter um código de acesso. Remova-o.")
    if audience is Audience.SCHOOL and school_id is None:
        raise AppError("school_required", "Selecione a escola.")
    if audience is not Audience.SCHOOL:
        school_id = class_id = None
    if expires_at is not None and expires_at <= datetime.now(UTC):
        raise AppError("invalid_expiry", "A validade deve ser no futuro.")
    n = Notification(
        event_id=event.id,
        audience=audience,
        school_id=school_id,
        class_id=class_id,
        title=title.strip(),
        body=body.strip(),
        expires_at=expires_at,
        created_by=actor.user.id if actor.user else None,
    )
    db.add(n)
    db.flush()
    feed.publish(
        db,
        event.id,
        "notification.created",
        audience=audience,
        school_id=school_id,
        class_id=class_id,
        payload={"notification_id": n.id},
    )
    audit.record(db, actor, "notification.create", "notification", n.id, event_id=event.id, audience=audience.value)
    return n


def _audience_filter(principal: Principal, event_id: int):
    if principal.kind is SessionKind.VISITOR:
        assert principal.passport is not None
        p = principal.passport
        school = (
            and_(
                Notification.audience == Audience.SCHOOL,
                Notification.school_id == p.school_id,
                or_(Notification.class_id.is_(None), Notification.class_id == p.class_id),
            )
            if p.school_id
            else false()
        )
        return or_(Notification.audience.in_([Audience.ALL, Audience.VISITORS]), school)
    allowed = [Audience.ALL]
    if principal.kind is SessionKind.TEAM or event_id in principal.team_projects:
        allowed.append(Audience.TEAMS)
    if principal.has_role(event_id, Role.ORGANIZER, Role.ATTENDANT):
        allowed.append(Audience.STAFF)
    return Notification.audience.in_(allowed)


def _reader(principal: Principal) -> dict[str, int]:
    if principal.kind is SessionKind.VISITOR:
        assert principal.passport is not None
        return {"passport_id": principal.passport.id}
    if principal.kind is SessionKind.TEAM:
        assert principal.project is not None
        return {"project_id": principal.project.id}
    assert principal.user is not None
    return {"user_id": principal.user.id}


def inbox(db: Session, principal: Principal, event_id: int, limit: int = 50) -> list[tuple[Notification, bool]]:
    now = datetime.now(UTC)
    reader = _reader(principal)
    col, val = next(iter(reader.items()))
    read_ids = set(db.scalars(select(NotificationRead.notification_id).where(getattr(NotificationRead, col) == val)))
    q = (
        select(Notification)
        .where(
            Notification.event_id == event_id,
            or_(Notification.expires_at.is_(None), Notification.expires_at > now),
            _audience_filter(principal, event_id),
        )
        .order_by(Notification.created_at.desc(), Notification.id.desc())
        .limit(limit)
    )
    return [(n, n.id in read_ids) for n in db.scalars(q)]


def mark_read(db: Session, principal: Principal, event_id: int, notification_id: int) -> None:
    visible = {n.id for n, _ in inbox(db, principal, event_id, limit=500)}
    if notification_id not in visible:
        raise NotFound("notification_not_found", "Aviso não encontrado.")
    db.execute(
        insert(NotificationRead).values(notification_id=notification_id, **_reader(principal)).on_conflict_do_nothing()
    )


def list_all(db: Session, event_id: int) -> list[Notification]:
    return list(
        db.scalars(
            select(Notification).where(Notification.event_id == event_id).order_by(Notification.id.desc()).limit(200)
        )
    )
