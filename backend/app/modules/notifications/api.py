"""Notification endpoints: organization broadcasts; inbox for staff, teams and visitors."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.models import Audience, Notification
from app.database.session import get_db
from app.modules.auth.deps import current_principal, current_user
from app.modules.auth.principal import ORGANIZER, Principal
from app.modules.events.service import get_event
from app.modules.notifications import service

router = APIRouter(prefix="/events/{event_id}/notifications", tags=["notifications"])


class NotificationIn(BaseModel):
    audience: Audience
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(default="", max_length=1000)
    school_id: int | None = None
    class_id: int | None = None
    expires_at: datetime | None = None


class NotificationOut(BaseModel):
    id: int
    audience: Audience
    title: str
    body: str
    school_id: int | None
    class_id: int | None
    created_at: datetime
    expires_at: datetime | None
    read: bool | None = None

    @classmethod
    def of(cls, n: Notification, read: bool | None = None) -> NotificationOut:
        return cls(
            id=n.id,
            audience=n.audience,
            title=n.title,
            body=n.body,
            school_id=n.school_id,
            class_id=n.class_id,
            created_at=n.created_at,
            expires_at=n.expires_at,
            read=read,
        )


@router.get("", response_model=list[NotificationOut])
def all_notifications(
    event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> list[NotificationOut]:
    get_event(db, p, event_id, *ORGANIZER)
    return [NotificationOut.of(n) for n in service.list_all(db, event_id)]


@router.post("", response_model=NotificationOut, status_code=201)
def create(
    event_id: int, body: NotificationIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> NotificationOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    if body.school_id is not None:
        from app.modules.schools.service import get_class, get_school

        s = get_school(db, e.id, body.school_id)
        if body.class_id is not None:
            get_class(db, s, body.class_id)
    n = service.create(db, p, e, body.audience, body.title, body.body, body.school_id, body.class_id, body.expires_at)
    db.commit()
    return NotificationOut.of(n)


@router.get("/inbox", response_model=list[NotificationOut])
def inbox(
    event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)
) -> list[NotificationOut]:
    """Notices for whoever is calling: visitor, team or staff member of this event."""
    get_event(db, p, event_id)
    return [NotificationOut.of(n, r) for n, r in service.inbox(db, p, event_id)]


@router.post("/{notification_id}/read", status_code=204)
def mark_read(
    event_id: int, notification_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_principal)
) -> Response:
    get_event(db, p, event_id)
    service.mark_read(db, p, event_id, notification_id)
    db.commit()
    return Response(status_code=204)
