"""Project endpoints (organization)."""

from __future__ import annotations

from decimal import Decimal

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import EvaluationScheme, Project
from app.database.session import get_db
from app.modules.auth.deps import current_user
from app.modules.auth.principal import ORGANIZER, Principal
from app.modules.events.service import get_event, require_editable
from app.modules.projects import service
from app.modules.projects.service import CriterionIn

router = APIRouter(prefix="/events/{event_id}/projects", tags=["projects"])


class CriterionSchema(BaseModel):
    label: str = Field(min_length=1, max_length=160)
    weight: Decimal = Field(default=Decimal("1"), gt=0, le=100, decimal_places=2)


class ProjectBase(BaseModel):
    title: str | None = Field(default=None, max_length=160)
    team_name: str | None = Field(default=None, max_length=160)
    summary: str | None = Field(default=None, max_length=2000)
    location: str | None = Field(default=None, max_length=200)
    course_id: int | None = None
    criteria: list[CriterionSchema] | None = Field(default=None, max_length=12)


class ProjectCreate(ProjectBase):
    code: str = Field(min_length=1, max_length=20)
    title: str = Field(min_length=1, max_length=160)  # type: ignore[assignment]
    criteria: list[CriterionSchema] = Field(min_length=1, max_length=12)  # type: ignore[assignment]


class ProjectUpdate(ProjectBase):
    is_active: bool | None = None


class CriterionOut(BaseModel):
    id: int
    label: str
    weight: Decimal


class SchemeOut(BaseModel):
    id: int
    version: int
    scale_min: int
    scale_max: int
    criteria: list[CriterionOut]

    @classmethod
    def of(cls, s: EvaluationScheme) -> SchemeOut:
        return cls(
            id=s.id,
            version=s.version,
            scale_min=s.scale_min,
            scale_max=s.scale_max,
            criteria=[CriterionOut(id=c.id, label=c.label, weight=c.weight) for c in s.criteria],
        )


class ProjectOut(BaseModel):
    id: int
    code: str
    title: str
    team_name: str
    summary: str
    location: str
    course_id: int | None
    is_active: bool
    scheme: SchemeOut | None
    stand_token: str | None = None  # organizers only
    has_team_access: bool | None = None

    @classmethod
    def of(cls, db: Session, p: Project, admin: bool) -> ProjectOut:
        scheme = db.get(EvaluationScheme, p.current_scheme_id) if p.current_scheme_id else None
        return cls(
            id=p.id,
            code=p.code,
            title=p.title,
            team_name=p.team_name,
            summary=p.summary,
            location=p.location,
            course_id=p.course_id,
            is_active=p.is_active,
            scheme=SchemeOut.of(scheme) if scheme else None,
            stand_token=p.stand_token if admin else None,
            has_team_access=(p.team_token_hash is not None) if admin else None,
        )


def _criteria(items: list[CriterionSchema]) -> list[CriterionIn]:
    return [CriterionIn(c.label, c.weight) for c in items]


@router.get("", response_model=list[ProjectOut])
def list_projects(
    event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> list[ProjectOut]:
    get_event(db, p, event_id)
    admin = p.has_role(event_id, *ORGANIZER)
    rows = db.scalars(select(Project).where(Project.event_id == event_id).order_by(Project.code))
    return [ProjectOut.of(db, r, admin) for r in rows if admin or r.is_active]


@router.post("", response_model=ProjectOut, status_code=201)
def create_project(
    event_id: int, body: ProjectCreate, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> ProjectOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    proj = service.create_project(
        db,
        p,
        e,
        code=body.code,
        title=body.title,
        criteria=_criteria(body.criteria),
        team_name=body.team_name or "",
        summary=body.summary or "",
        location=body.location or "",
        course_id=body.course_id,
    )
    db.commit()
    return ProjectOut.of(db, proj, True)


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(
    event_id: int, project_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> ProjectOut:
    get_event(db, p, event_id, *ORGANIZER)
    return ProjectOut.of(db, service.get_project(db, event_id, project_id), True)


@router.patch("/{project_id}", response_model=ProjectOut)
def update_project(
    event_id: int,
    project_id: int,
    body: ProjectUpdate,
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
) -> ProjectOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    proj = service.get_project(db, event_id, project_id)
    fields = body.model_dump(exclude_unset=True)
    kwargs: dict = {k: fields[k] for k in ("title", "team_name", "summary", "location") if k in fields}
    if "course_id" in fields:
        kwargs["course_id"] = fields["course_id"]
    if body.criteria is not None:
        kwargs["criteria"] = _criteria(body.criteria)
    service.update_project(db, p, proj, **kwargs)
    if body.is_active is not None and body.is_active != proj.is_active:
        service.set_active(db, p, proj, body.is_active)
    db.commit()
    return ProjectOut.of(db, proj, True)


@router.delete("/{project_id}", status_code=204)
def delete_project(
    event_id: int, project_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> Response:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    service.delete_project(db, p, service.get_project(db, event_id, project_id))
    db.commit()
    return Response(status_code=204)


class StandTokenOut(BaseModel):
    stand_token: str


class TeamTokenOut(BaseModel):
    team_token: str
    note: str = "Guarde este código: ele não será exibido novamente."


@router.post("/{project_id}/stand-token", response_model=StandTokenOut)
def rotate_stand(
    event_id: int, project_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> StandTokenOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    require_editable(e)
    t = service.rotate_stand_token(db, p, service.get_project(db, event_id, project_id))
    db.commit()
    return StandTokenOut(stand_token=t)


@router.post("/{project_id}/team-token", response_model=TeamTokenOut)
def rotate_team(
    event_id: int, project_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> TeamTokenOut:
    get_event(db, p, event_id, *ORGANIZER)
    t = service.rotate_team_token(db, p, service.get_project(db, event_id, project_id))
    db.commit()
    return TeamTokenOut(team_token=t)


@router.get("/{project_id}/schemes", response_model=list[SchemeOut])
def scheme_history(
    event_id: int, project_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> list[SchemeOut]:
    get_event(db, p, event_id, *ORGANIZER)
    proj = service.get_project(db, event_id, project_id)
    rows = db.scalars(
        select(EvaluationScheme).where(EvaluationScheme.project_id == proj.id).order_by(EvaluationScheme.version)
    )
    return [SchemeOut.of(s) for s in rows]
