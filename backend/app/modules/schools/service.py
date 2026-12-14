"""Schools, classes and bus-call alerts (pause/resume evaluations of a school or class)."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.database.models import Alert, Audience, Event, Notification, Passport, School, SchoolClass
from app.modules import audit, feed
from app.modules.auth.principal import Principal

DEFAULT_ALERT = "Visitantes desta escola: retornem ao ônibus."


def get_school(db: Session, event_id: int, school_id: int) -> School:
    s = db.get(School, school_id)
    if s is None or s.event_id != event_id:
        raise NotFound("school_not_found", "Escola não encontrada.")
    return s


def get_class(db: Session, school: School, class_id: int) -> SchoolClass:
    c = db.get(SchoolClass, class_id)
    if c is None or c.school_id != school.id:
        raise NotFound("class_not_found", "Turma não encontrada nesta escola.")
    return c


def _flush_unique(db: Session, message: str) -> None:
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as e:
        raise Conflict("name_taken", message) from e


def create_school(db: Session, actor: Principal, event: Event, name: str) -> School:
    s = School(event_id=event.id, name=name.strip())
    db.add(s)
    _flush_unique(db, "Já existe uma escola com esse nome.")
    audit.record(db, actor, "school.create", "school", s.id, event_id=event.id)
    return s


def rename_school(db: Session, actor: Principal, school: School, name: str) -> School:
    school.name = name.strip()
    _flush_unique(db, "Já existe uma escola com esse nome.")
    audit.record(db, actor, "school.rename", "school", school.id, event_id=school.event_id)
    return school


def create_class(db: Session, actor: Principal, school: School, name: str) -> SchoolClass:
    c = SchoolClass(school_id=school.id, name=name.strip())
    db.add(c)
    _flush_unique(db, "Essa escola já tem uma turma com esse nome.")
    audit.record(db, actor, "class.create", "class", c.id, event_id=school.event_id)
    return c


def delete_class(db: Session, actor: Principal, school: School, klass: SchoolClass) -> None:
    """Legacy behaviour: passports keep the school without class; the class alerts go away."""
    db.execute(update(Passport).where(Passport.class_id == klass.id).values(class_id=None))
    db.execute(delete(Alert).where(Alert.class_id == klass.id))
    db.delete(klass)
    audit.record(db, actor, "class.delete", "class", klass.id, event_id=school.event_id)


def delete_school(db: Session, actor: Principal, school: School) -> None:
    """Legacy behaviour: passports become free visitors; the school alerts go away."""
    db.execute(update(Passport).where(Passport.school_id == school.id).values(school_id=None, class_id=None))
    db.execute(delete(Alert).where(Alert.school_id == school.id))
    db.execute(delete(SchoolClass).where(SchoolClass.school_id == school.id))
    db.delete(school)
    audit.record(db, actor, "school.delete", "school", school.id, event_id=school.event_id)


def overview(db: Session, event_id: int) -> list[dict]:
    """Schools with classes, passport counts and active alerts: three queries in total."""
    per_class = dict(
        db.execute(
            select(Passport.class_id, func.count()).where(Passport.event_id == event_id).group_by(Passport.class_id)
        ).all()
    )
    per_school = dict(
        db.execute(
            select(Passport.school_id, func.count()).where(Passport.event_id == event_id).group_by(Passport.school_id)
        ).all()
    )
    alerts = list(
        db.scalars(select(Alert).where(Alert.event_id == event_id, Alert.ended_at.is_(None)).order_by(Alert.id.desc()))
    )
    out = []
    for s in db.scalars(select(School).where(School.event_id == event_id).order_by(School.name)):
        out.append(
            {
                "id": s.id,
                "name": s.name,
                "passports": per_school.get(s.id, 0),
                "classes": [{"id": c.id, "name": c.name, "passports": per_class.get(c.id, 0)} for c in s.classes],
                "alerts": [a for a in alerts if a.school_id == s.id],
            }
        )
    return out


# ----------------------------------------------------------------------------- alerts
def create_alert(
    db: Session, actor: Principal, event: Event, school: School, klass: SchoolClass | None, message: str
) -> Alert:
    msg = message.strip()[:300] or DEFAULT_ALERT
    a = Alert(
        event_id=event.id,
        school_id=school.id,
        class_id=klass.id if klass else None,
        message=msg,
        created_by=actor.user.id if actor.user else None,
    )
    db.add(a)
    db.flush()
    target = f"{school.name}{' · ' + klass.name if klass else ' (escola inteira)'}"
    # Visitors of the school/class see it on their passport; staff and teams get a notice.
    db.add(
        Notification(
            event_id=event.id,
            audience=Audience.SCHOOL,
            school_id=school.id,
            class_id=a.class_id,
            alert_id=a.id,
            title="Chamada para o ônibus",
            body=msg,
        )
    )
    db.add(
        Notification(
            event_id=event.id,
            audience=Audience.STAFF,
            alert_id=a.id,
            title=f"Chamada: {target}",
            body="Avise os visitantes dessa escola que estiverem por perto.",
        )
    )
    db.add(
        Notification(
            event_id=event.id,
            audience=Audience.TEAMS,
            alert_id=a.id,
            title=f"Chamada: {target}",
            body="Visitantes dessa escola estão sendo chamados de volta ao ônibus.",
        )
    )
    feed.publish(
        db,
        event.id,
        "alert.created",
        audience=Audience.ALL,
        school_id=school.id,
        class_id=a.class_id,
        payload={"alert_id": a.id},
    )
    audit.record(db, actor, "alert.create", "alert", a.id, event_id=event.id, school_id=school.id, class_id=a.class_id)
    return a


def end_alert(db: Session, actor: Principal, event: Event, alert_id: int) -> Alert:
    a = db.get(Alert, alert_id)
    if a is None or a.event_id != event.id:
        raise NotFound("alert_not_found", "Chamada não encontrada.")
    if a.ended_at is None:
        a.ended_at = datetime.now(UTC)
        db.execute(update(Notification).where(Notification.alert_id == a.id).values(expires_at=a.ended_at))
        feed.publish(
            db,
            event.id,
            "alert.ended",
            audience=Audience.ALL,
            school_id=a.school_id,
            class_id=a.class_id,
            payload={"alert_id": a.id},
        )
        audit.record(db, actor, "alert.end", "alert", a.id, event_id=event.id)
    return a


def active_alerts(db: Session, event_id: int) -> list[tuple[Alert, str, str | None]]:
    q = (
        select(Alert, School.name, SchoolClass.name)
        .join(School, School.id == Alert.school_id)
        .outerjoin(SchoolClass, SchoolClass.id == Alert.class_id)
        .where(Alert.event_id == event_id, Alert.ended_at.is_(None))
        .order_by(Alert.id.desc())
    )
    return [(a, s, c) for a, s, c in db.execute(q)]
