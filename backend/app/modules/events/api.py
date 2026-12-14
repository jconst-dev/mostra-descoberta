"""Event endpoints: lifecycle, settings, memberships, courses."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.database.models import Course, Event, EventStatus, Project, Role
from app.database.session import get_db
from app.modules import audit
from app.modules.auth.deps import current_user, superadmin
from app.modules.auth.principal import ORGANIZER, Principal
from app.modules.events import service

router = APIRouter(prefix="/events", tags=["events"])


class EventSettings(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    timezone: str | None = Field(default=None, max_length=64)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    challenge_goal: int | None = Field(default=None, ge=1, le=100)
    completion_target_pct: int | None = Field(default=None, ge=0, le=100)
    ranking_min_evaluations: int | None = Field(default=None, ge=1)
    ranking_min_score: Decimal | None = Field(default=None, ge=1, le=5, decimal_places=2)
    ranking_min_evaluations_for_score: int | None = Field(default=None, ge=1)


class EventCreate(EventSettings):
    slug: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=1, max_length=160)  # type: ignore[assignment]


class EventOut(BaseModel):
    id: int
    slug: str
    name: str
    status: EventStatus
    timezone: str
    starts_at: datetime | None
    ends_at: datetime | None
    challenge_goal: int
    completion_target_pct: int
    ranking_min_evaluations: int
    ranking_min_score: Decimal
    ranking_min_evaluations_for_score: int
    ranking_policy: str
    results_published: bool
    my_roles: list[str] = []

    @classmethod
    def of(cls, e: Event, principal: Principal | None = None) -> EventOut:
        roles: list[str] = []
        if principal is not None:
            roles = sorted(r.value for r in principal.roles.get(e.id, set()))
            if principal.is_superadmin:
                roles = ["superadmin", *roles]
        return cls(
            id=e.id,
            slug=e.slug,
            name=e.name,
            status=e.status,
            timezone=e.timezone,
            starts_at=e.starts_at,
            ends_at=e.ends_at,
            challenge_goal=e.challenge_goal,
            completion_target_pct=e.completion_target_pct,
            ranking_min_evaluations=e.ranking_min_evaluations,
            ranking_min_score=e.ranking_min_score,
            ranking_min_evaluations_for_score=e.ranking_min_evaluations_for_score,
            ranking_policy=e.ranking_policy,
            results_published=e.results_published,
            my_roles=roles,
        )


@router.get("", response_model=list[EventOut])
def list_events(db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> list[EventOut]:
    return [EventOut.of(e, p) for e in service.list_events(db, p)]


@router.post("", response_model=EventOut, status_code=201)
def create_event(body: EventCreate, db: Session = Depends(get_db), p: Principal = Depends(superadmin)) -> EventOut:
    data = body.model_dump(exclude={"slug", "name"}, exclude_none=True)
    e = service.create_event(db, p, body.slug, body.name, **data)
    db.commit()
    return EventOut.of(e, p)


@router.get("/{event_id}", response_model=EventOut)
def get_event(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> EventOut:
    return EventOut.of(service.get_event(db, p, event_id), p)


@router.patch("/{event_id}", response_model=EventOut)
def update_event(
    event_id: int, body: EventSettings, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> EventOut:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    service.update_event(db, p, e, body.model_dump(exclude_unset=True))
    db.commit()
    return EventOut.of(e, p)


class StatusIn(BaseModel):
    status: EventStatus


@router.post("/{event_id}/status", response_model=EventOut)
def change_status(
    event_id: int, body: StatusIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> EventOut:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    # Row lock: closing races with evaluations, which lock the event row as well (FOR SHARE).
    db.refresh(e, with_for_update=True)
    service.change_status(db, p, e, body.status)
    db.commit()
    return EventOut.of(e, p)


class PublishIn(BaseModel):
    published: bool


@router.post("/{event_id}/results-publication", response_model=EventOut)
def publish(
    event_id: int, body: PublishIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> EventOut:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    service.set_results_published(db, p, e, body.published)
    db.commit()
    return EventOut.of(e, p)


class DuplicateIn(BaseModel):
    slug: str = Field(min_length=2, max_length=60)
    name: str = Field(min_length=1, max_length=160)


@router.post("/{event_id}/duplicate", response_model=EventOut, status_code=201)
def duplicate(
    event_id: int, body: DuplicateIn, db: Session = Depends(get_db), p: Principal = Depends(superadmin)
) -> EventOut:
    src = service.get_event(db, p, event_id)
    e = service.duplicate_event(db, p, src, body.slug, body.name)
    db.commit()
    return EventOut.of(e, p)


# ----------------------------------------------------------------------------- members
class MemberIn(BaseModel):
    email: str = Field(max_length=254)
    role: Role
    project_id: int | None = None


class MemberOut(BaseModel):
    id: int
    user_id: int
    email: str
    display_name: str
    role: Role
    project_id: int | None


@router.get("/{event_id}/members", response_model=list[MemberOut])
def list_members(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> list[MemberOut]:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    return [
        MemberOut(
            id=m.id, user_id=u.id, email=u.email, display_name=u.display_name, role=m.role, project_id=m.project_id
        )
        for m, u in service.list_members(db, e)
    ]


@router.post("/{event_id}/members", response_model=MemberOut, status_code=201)
def add_member(
    event_id: int, body: MemberIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> MemberOut:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    m = service.add_member(db, p, e, body.email, body.role, body.project_id)
    db.commit()
    u = m.user_id
    from app.database.models import User

    user = db.get(User, u)
    assert user is not None
    return MemberOut(
        id=m.id, user_id=u, email=user.email, display_name=user.display_name, role=m.role, project_id=m.project_id
    )


@router.delete("/{event_id}/members/{membership_id}", status_code=204)
def remove_member(
    event_id: int, membership_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> Response:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    service.remove_member(db, p, e, membership_id)
    db.commit()
    return Response(status_code=204)


# ----------------------------------------------------------------------------- courses
class CourseIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


class CourseOut(BaseModel):
    id: int
    name: str
    projects: int = 0


@router.get("/{event_id}/courses", response_model=list[CourseOut])
def list_courses(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> list[CourseOut]:
    service.get_event(db, p, event_id)
    q = (
        select(Course, func.count(Project.id))
        .outerjoin(Project, (Project.course_id == Course.id) & Project.is_active)
        .where(Course.event_id == event_id)
        .group_by(Course.id)
        .order_by(Course.name)
    )
    return [CourseOut(id=c.id, name=c.name, projects=n) for c, n in db.execute(q)]


def _save_course(db: Session, course: Course) -> None:
    try:
        db.flush()
    except IntegrityError as e:
        db.rollback()
        raise Conflict("course_name_taken", "Já existe um curso com esse nome.") from e


@router.post("/{event_id}/courses", response_model=CourseOut, status_code=201)
def create_course(
    event_id: int, body: CourseIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> CourseOut:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    service.require_editable(e)
    c = Course(event_id=e.id, name=body.name.strip())
    db.add(c)
    _save_course(db, c)
    audit.record(db, p, "course.create", "course", c.id, event_id=e.id)
    db.commit()
    return CourseOut(id=c.id, name=c.name)


def _course(db: Session, event_id: int, course_id: int) -> Course:
    c = db.get(Course, course_id)
    if c is None or c.event_id != event_id:
        raise NotFound("course_not_found", "Curso não encontrado.")
    return c


@router.patch("/{event_id}/courses/{course_id}", response_model=CourseOut)
def rename_course(
    event_id: int, course_id: int, body: CourseIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> CourseOut:
    e = service.get_event(db, p, event_id, *ORGANIZER)
    service.require_editable(e)
    c = _course(db, e.id, course_id)
    c.name = body.name.strip()
    _save_course(db, c)
    audit.record(db, p, "course.rename", "course", c.id, event_id=e.id)
    db.commit()
    return CourseOut(id=c.id, name=c.name)


@router.delete("/{event_id}/courses/{course_id}", status_code=204)
def delete_course(
    event_id: int, course_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> Response:
    """Legacy behaviour: projects of the course become 'sem curso'."""
    e = service.get_event(db, p, event_id, *ORGANIZER)
    service.require_editable(e)
    c = _course(db, e.id, course_id)
    for proj in db.scalars(select(Project).where(Project.course_id == c.id)):
        proj.course_id = None
    db.flush()
    db.delete(c)
    audit.record(db, p, "course.delete", "course", c.id, event_id=e.id)
    db.commit()
    return Response(status_code=204)
