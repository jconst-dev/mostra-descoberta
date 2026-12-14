"""Evaluation endpoints: visitor (stand + submit + project map), team results, jury, ranking."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field, StrictInt
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import Forbidden
from app.database.models import Alert, Course, Evaluation, EvaluatorKind, Event, Project, School, SchoolClass
from app.database.session import get_db
from app.modules.auth.deps import (
    client_ip,
    current_principal,
    current_team,
    current_user,
    current_visitor,
    optional_principal,
    set_session_cookies,
    settings_dep,
)
from app.modules.auth.principal import JUDGE, ORGANIZER, Principal
from app.modules.auth.service import revoke_session
from app.modules.evaluations import service
from app.modules.events.service import get_event
from app.modules.passports.api import BadgeOut, ProgressOut, progress
from app.modules.projects.api import SchemeOut
from app.modules.projects.service import current_scheme, get_project
from app.modules.ranking.service import ranking

visitor_router = APIRouter(prefix="/visitor", tags=["visitor"])
team_router = APIRouter(prefix="/team", tags=["team"])
router = APIRouter(prefix="/events/{event_id}", tags=["results"])


# ----------------------------------------------------------------------------- visitor
class StandOut(BaseModel):
    project_id: int
    code: str
    title: str
    team_name: str
    summary: str
    location: str
    course: str | None
    scheme: SchemeOut
    already_evaluated: bool


class ProjectPublic(BaseModel):
    id: int
    code: str
    title: str
    team_name: str
    summary: str
    location: str
    course: str | None
    evaluated: bool


class EvaluateIn(BaseModel):
    stand_token: str = Field(min_length=3, max_length=16)
    scores: list[StrictInt] = Field(min_length=1, max_length=12)


class EvaluateOut(BaseModel):
    points: int
    replayed: bool
    new_badges: list[BadgeOut]
    passport: ProgressOut


def _course_name(db: Session, course_id: int | None) -> str | None:
    c = db.get(Course, course_id) if course_id else None
    return c.name if c else None


@visitor_router.get("/projects", response_model=list[ProjectPublic])
def visitor_projects(db: Session = Depends(get_db), v: Principal = Depends(current_visitor)) -> list[ProjectPublic]:
    """'Onde estão os projetos?': public data only, never stand tokens."""
    assert v.passport is not None
    done = set(db.scalars(select(Evaluation.project_id).where(Evaluation.passport_id == v.passport.id)))
    courses = dict(db.execute(select(Course.id, Course.name).where(Course.event_id == v.passport.event_id)).all())
    rows = db.scalars(
        select(Project).where(Project.event_id == v.passport.event_id, Project.is_active).order_by(Project.code)
    )
    return [
        ProjectPublic(
            id=p.id,
            code=p.code,
            title=p.title,
            team_name=p.team_name,
            summary=p.summary,
            location=p.location,
            course=courses.get(p.course_id) if p.course_id else None,
            evaluated=p.id in done,
        )
        for p in rows
    ]


@visitor_router.get("/stands/{stand_token}", response_model=StandOut)
def stand(stand_token: str, db: Session = Depends(get_db), v: Principal = Depends(current_visitor)) -> StandOut:
    """Evaluation form. Note: knowing the stand code does not prove physical presence."""
    assert v.passport is not None
    p = service.project_by_stand(db, v.passport.event_id, stand_token)
    done = db.scalar(
        select(Evaluation.id).where(Evaluation.passport_id == v.passport.id, Evaluation.project_id == p.id)
    )
    return StandOut(
        project_id=p.id,
        code=p.code,
        title=p.title,
        team_name=p.team_name,
        summary=p.summary,
        location=p.location,
        course=_course_name(db, p.course_id),
        scheme=SchemeOut.of(current_scheme(db, p)),
        already_evaluated=done is not None,
    )


@visitor_router.post("/evaluations", response_model=EvaluateOut)
def evaluate(
    body: EvaluateIn, response: Response, db: Session = Depends(get_db), v: Principal = Depends(current_visitor)
) -> EvaluateOut:
    res = service.submit_visitor(db, v, body.stand_token, list(body.scores))
    db.commit()
    assert v.passport is not None
    db.refresh(v.passport)
    response.status_code = 200 if res.replayed else 201
    return EvaluateOut(
        points=res.evaluation.total,
        replayed=res.replayed,
        new_badges=[
            BadgeOut(
                key=d.key,
                icon=d.icon,
                name=d.name,
                description=d.description,
                is_main=d.is_main,
                earned=True,
                earned_at=None,
            )
            for d in res.new_badges
        ],
        passport=progress(db, v.passport),
    )


# ----------------------------------------------------------------------------- team
class CriterionStatsOut(BaseModel):
    criterion_id: int
    label: str
    mean: float | None
    distribution: dict[int, int]


class SchemeStatsOut(BaseModel):
    scheme_id: int
    version: int
    evaluations: int
    criteria: list[CriterionStatsOut]


class TeamRecord(BaseModel):
    scores: list[int]
    total: int
    created_at: datetime


class ResultsOut(BaseModel):
    project_id: int
    code: str
    title: str
    team_name: str
    evaluations: int
    total_points: int
    mean: float | None
    schemes: list[SchemeStatsOut]
    records: list[TeamRecord]  # anonymous: no passport code or school
    alerts: list[str]


def _results(db: Session, project: Project) -> ResultsOut:
    st = service.project_stats(db, project)
    evs = db.scalars(
        select(Evaluation)
        .where(Evaluation.project_id == project.id, Evaluation.evaluator_kind == EvaluatorKind.VISITOR)
        .order_by(Evaluation.id.desc())
    )
    alerts = db.execute(
        select(Alert, School.name, SchoolClass.name)
        .join(School, School.id == Alert.school_id)
        .outerjoin(SchoolClass, SchoolClass.id == Alert.class_id)
        .where(Alert.event_id == project.event_id, Alert.ended_at.is_(None))
        .order_by(Alert.id.desc())
    )
    return ResultsOut(
        project_id=project.id,
        code=project.code,
        title=project.title,
        team_name=project.team_name,
        evaluations=st.evaluations,
        total_points=st.total_points,
        mean=st.mean,
        schemes=[
            SchemeStatsOut(
                scheme_id=s.scheme_id,
                version=s.version,
                evaluations=s.evaluations,
                criteria=[CriterionStatsOut(**c.__dict__) for c in s.criteria],
            )
            for s in st.schemes
        ],
        records=[TeamRecord(scores=[s.score for s in e.scores], total=e.total, created_at=e.created_at) for e in evs],
        alerts=[f"{s}{' · ' + c if c else ''}: {a.message}" for a, s, c in alerts],
    )


class TeamSessionIn(BaseModel):
    token: str = Field(min_length=5, max_length=20)


@team_router.post("/session", response_model=ResultsOut)
def team_session(
    body: TeamSessionIn,
    request: Request,
    response: Response,
    db: Session = Depends(get_db),
    settings: Settings = Depends(settings_dep),
    previous: Principal | None = Depends(optional_principal),
) -> ResultsOut:
    """Team access code (shown once to the organization) exchanged for a session cookie."""
    from datetime import timedelta

    from app.core import ratelimit
    from app.core.errors import NotFound
    from app.core.security import normalize_code, sha256
    from app.database.models import SessionKind
    from app.modules.auth.service import create_session

    key, limit, window = f"team:{client_ip(request)}", settings.login_rate_limit * 3, settings.login_rate_window_seconds
    ratelimit.guard(key, limit, window)  # only wrong codes count (teams often share one network)
    project = db.scalar(select(Project).where(Project.team_token_hash == sha256(normalize_code(body.token))))
    if project is None or not project.is_active:
        ratelimit.hit(key, limit, window)
        raise NotFound("team_link_invalid", "Link da equipe inválido. Peça um novo à organização.")
    if previous is not None:
        revoke_session(db, previous.session)
    issued = create_session(db, SessionKind.TEAM, timedelta(days=settings.visitor_session_ttl_days), project=project)
    db.commit()
    set_session_cookies(response, issued, settings)
    return _results(db, project)


@team_router.get("/results", response_model=ResultsOut)
def team_results(db: Session = Depends(get_db), t: Principal = Depends(current_team)) -> ResultsOut:
    assert t.project is not None
    return _results(db, t.project)


@router.get("/projects/{project_id}/results", response_model=ResultsOut)
def project_results(
    event_id: int, project_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> ResultsOut:
    """Organizers: any project. Team members (user accounts): only their own project."""
    get_event(db, p, event_id)
    if not p.can_see_project_results(event_id, project_id):
        raise Forbidden("forbidden", "Você só pode ver os resultados do seu projeto.")
    return _results(db, get_project(db, event_id, project_id))


# ----------------------------------------------------------------------------- jury
class JuryIn(BaseModel):
    scores: list[StrictInt] = Field(min_length=1, max_length=12)


@router.post("/projects/{project_id}/jury-evaluations", status_code=201)
def jury_evaluate(
    event_id: int,
    project_id: int,
    body: JuryIn,
    response: Response,
    db: Session = Depends(get_db),
    p: Principal = Depends(current_user),
) -> dict:
    e = get_event(db, p, event_id, *JUDGE)
    res = service.submit_judge(db, p, e, get_project(db, event_id, project_id), list(body.scores))
    db.commit()
    response.status_code = 200 if res.replayed else 201
    return {"points": res.evaluation.total, "replayed": res.replayed}


# ----------------------------------------------------------------------------- ranking
class RankOut(BaseModel):
    project_id: int
    code: str
    title: str
    team_name: str
    course_id: int | None
    course: str | None
    evaluations: int
    total_points: int
    mean: float | None
    by_evaluations: bool
    by_score: bool
    eligible: bool
    position: int | None


class RankingOut(BaseModel):
    policy: str
    kind: str
    min_evaluations: int
    min_score: str
    min_evaluations_for_score: int
    published: bool
    rows: list[RankOut]


@router.get("/ranking", response_model=RankingOut)
def get_ranking(
    event_id: int,
    course_id: int | None = None,
    without_course: bool = False,
    kind: EvaluatorKind = EvaluatorKind.VISITOR,
    db: Session = Depends(get_db),
    p: Principal = Depends(current_principal),
) -> RankingOut:
    """Organizers always; anyone linked to the event (teams, visitors, staff) only once published."""
    e: Event = get_event(db, p, event_id)
    if not p.has_role(event_id, *ORGANIZER) and not e.results_published:
        raise Forbidden("results_not_published", "O ranking ainda não foi divulgado pela organização.")
    rows = ranking(db, e, course_id, without_course, kind)
    return RankingOut(
        policy=e.ranking_policy,
        kind=kind.value,
        min_evaluations=e.ranking_min_evaluations,
        min_score=str(e.ranking_min_score),
        min_evaluations_for_score=e.ranking_min_evaluations_for_score,
        published=e.results_published,
        rows=[
            RankOut(**{k: getattr(r, k) for k in RankOut.model_fields if k != "eligible"}, eligible=r.eligible)
            for r in rows
        ],
    )
