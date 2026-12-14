"""Schools, classes and bus-call alert endpoints."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.database.session import get_db
from app.modules.auth.deps import current_user
from app.modules.auth.principal import ORGANIZER, STAFF, Principal
from app.modules.events.service import get_event, require_editable
from app.modules.schools import service

router = APIRouter(prefix="/events/{event_id}", tags=["schools"])


class NameIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class ClassOut(BaseModel):
    id: int
    name: str
    passports: int = 0


class AlertOut(BaseModel):
    id: int
    school_id: int
    class_id: int | None
    school: str | None = None
    school_class: str | None = None
    message: str
    created_at: datetime
    ended_at: datetime | None


class SchoolOut(BaseModel):
    id: int
    name: str
    passports: int = 0
    classes: list[ClassOut] = []
    alerts: list[AlertOut] = []


@router.get("/schools", response_model=list[SchoolOut])
def list_schools(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> list[SchoolOut]:
    get_event(db, p, event_id, *STAFF)
    return [
        SchoolOut(
            id=s["id"],
            name=s["name"],
            passports=s["passports"],
            classes=[ClassOut(**c) for c in s["classes"]],
            alerts=[
                AlertOut(
                    id=a.id,
                    school_id=a.school_id,
                    class_id=a.class_id,
                    message=a.message,
                    created_at=a.created_at,
                    ended_at=a.ended_at,
                )
                for a in s["alerts"]
            ],
        )
        for s in service.overview(db, event_id)
    ]


@router.post("/schools", response_model=SchoolOut, status_code=201)
def create_school(
    event_id: int, body: NameIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> SchoolOut:
    e = get_event(db, p, event_id, *STAFF)  # attendants register schools at the desk, like the legacy
    require_editable(e)
    s = service.create_school(db, p, e, body.name)
    db.commit()
    return SchoolOut(id=s.id, name=s.name)


@router.patch("/schools/{school_id}", response_model=SchoolOut)
def rename_school(
    event_id: int, school_id: int, body: NameIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> SchoolOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    s = service.rename_school(db, p, service.get_school(db, e.id, school_id), body.name)
    db.commit()
    return SchoolOut(id=s.id, name=s.name)


@router.delete("/schools/{school_id}", status_code=204)
def delete_school(
    event_id: int, school_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> Response:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    service.delete_school(db, p, service.get_school(db, e.id, school_id))
    db.commit()
    return Response(status_code=204)


@router.post("/schools/{school_id}/classes", response_model=ClassOut, status_code=201)
def create_class(
    event_id: int, school_id: int, body: NameIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> ClassOut:
    e = get_event(db, p, event_id, *STAFF)
    require_editable(e)
    c = service.create_class(db, p, service.get_school(db, e.id, school_id), body.name)
    db.commit()
    return ClassOut(id=c.id, name=c.name)


@router.delete("/schools/{school_id}/classes/{class_id}", status_code=204)
def delete_class(
    event_id: int, school_id: int, class_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> Response:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    s = service.get_school(db, e.id, school_id)
    service.delete_class(db, p, s, service.get_class(db, s, class_id))
    db.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------------------- alerts
class AlertIn(BaseModel):
    school_id: int
    class_id: int | None = None
    message: str = Field(default="", max_length=300)


def _alert_out(a, school: str | None = None, klass: str | None = None) -> AlertOut:
    return AlertOut(
        id=a.id,
        school_id=a.school_id,
        class_id=a.class_id,
        school=school,
        school_class=klass,
        message=a.message,
        created_at=a.created_at,
        ended_at=a.ended_at,
    )


@router.get("/alerts", response_model=list[AlertOut])
def list_alerts(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> list[AlertOut]:
    """Active bus calls: attendants and organizers (teams see them on their results page)."""
    get_event(db, p, event_id, *STAFF)
    return [_alert_out(a, s, c) for a, s, c in service.active_alerts(db, event_id)]


@router.post("/alerts", response_model=AlertOut, status_code=201)
def create_alert(
    event_id: int, body: AlertIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> AlertOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    s = service.get_school(db, e.id, body.school_id)
    k = service.get_class(db, s, body.class_id) if body.class_id else None
    a = service.create_alert(db, p, e, s, k, body.message)
    db.commit()
    return _alert_out(a, s.name, k.name if k else None)


@router.post("/alerts/{alert_id}/end", response_model=AlertOut)
def end_alert(
    event_id: int, alert_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> AlertOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    a = service.end_alert(db, p, e, alert_id)
    db.commit()
    return _alert_out(a)
