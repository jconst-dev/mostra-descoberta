"""Projects, versioned evaluation criteria and project credentials (stand / team tokens)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import Decimal

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, NotFound
from app.core.security import random_code, sha256
from app.database.models import Course, Criterion, Evaluation, EvaluationScheme, Event, Project
from app.modules import audit
from app.modules.auth.principal import Principal
from app.modules.auth.service import revoke_sessions

CODE = re.compile(r"^[A-Z0-9][A-Z0-9-]{0,19}$")
STAND_TOKEN_LENGTH = 8  # 40 bits; legacy tokens (5 chars) stay valid until rotated
MAX_CRITERIA = 12
UNSET = object()  # "field not sent" (distinct from None = "no course")


@dataclass(frozen=True)
class CriterionIn:
    label: str
    weight: Decimal = Decimal("1")


def new_stand_token(db: Session) -> str:
    while True:
        t = random_code(STAND_TOKEN_LENGTH)
        if db.scalar(select(Project.id).where(Project.stand_token == t)) is None:
            return t


def new_team_token() -> str:
    return random_code(12, prefix="EQ-")


def _check_criteria(criteria: list[CriterionIn]) -> list[CriterionIn]:
    cleaned = [CriterionIn(c.label.strip(), Decimal(str(c.weight))) for c in criteria if c.label.strip()]
    if not cleaned:
        raise AppError("criteria_required", "Informe ao menos um critério.")
    if len(cleaned) > MAX_CRITERIA:
        raise AppError("too_many_criteria", f"Use no máximo {MAX_CRITERIA} critérios.")
    for c in cleaned:
        if len(c.label) > 160:
            raise AppError("invalid_criteria", "Nome de critério longo demais.")
        if not (Decimal("0") < c.weight <= Decimal("100")):
            raise AppError("invalid_weight", "Pesos devem ser positivos (até 100).")
    if len({c.label.lower() for c in cleaned}) != len(cleaned):
        raise AppError("duplicate_criteria", "Há critérios repetidos.")
    return cleaned


def normalize_code(code: str) -> str:
    c = re.sub(r"\s+", "", code).upper()
    if not CODE.match(c):
        raise AppError("invalid_code", "Código do projeto: use letras, números e hífen (até 20 caracteres).")
    return c


def _check_course(db: Session, event_id: int, course_id: int | None) -> None:
    if (
        course_id is not None
        and db.scalar(select(Course.id).where(Course.id == course_id, Course.event_id == event_id)) is None
    ):
        raise NotFound("course_not_found", "Curso não encontrado neste evento.")


def scheme_in_use(db: Session, scheme_id: int) -> bool:
    return bool(db.scalar(select(exists().where(Evaluation.scheme_id == scheme_id))))


def _new_scheme(db: Session, project: Project, criteria: list[CriterionIn]) -> EvaluationScheme:
    last = db.scalar(select(func.max(EvaluationScheme.version)).where(EvaluationScheme.project_id == project.id)) or 0
    scheme = EvaluationScheme(project_id=project.id, version=last + 1)
    scheme.criteria = [Criterion(position=i, label=c.label, weight=c.weight) for i, c in enumerate(criteria)]
    db.add(scheme)
    db.flush()
    project.current_scheme_id = scheme.id
    return scheme


def current_scheme(db: Session, project: Project) -> EvaluationScheme:
    scheme = db.get(EvaluationScheme, project.current_scheme_id) if project.current_scheme_id else None
    if scheme is None:
        raise Conflict("no_criteria", "Projeto sem critérios de avaliação.")
    return scheme


def create_project(
    db: Session,
    actor: Principal,
    event: Event,
    *,
    code: str,
    title: str,
    criteria: list[CriterionIn],
    team_name: str = "",
    summary: str = "",
    location: str = "",
    course_id: int | None = None,
) -> Project:
    code = normalize_code(code)
    if not title.strip():
        raise AppError("title_required", "Informe o título do projeto.")
    criteria = _check_criteria(criteria)
    _check_course(db, event.id, course_id)
    if db.scalar(select(Project.id).where(Project.event_id == event.id, Project.code == code)):
        raise Conflict("project_code_taken", "Já existe um projeto com este código.")
    p = Project(
        event_id=event.id,
        code=code,
        title=title.strip(),
        team_name=team_name.strip(),
        summary=summary.strip(),
        location=location.strip(),
        course_id=course_id,
        stand_token=new_stand_token(db),
    )
    db.add(p)
    db.flush()
    _new_scheme(db, p, criteria)
    audit.record(db, actor, "project.create", "project", p.id, event_id=event.id, project_code=code)
    return p


def update_project(
    db: Session,
    actor: Principal,
    project: Project,
    *,
    title: str | None = None,
    team_name: str | None = None,
    summary: str | None = None,
    location: str | None = None,
    course_id: int | object | None = UNSET,
    criteria: list[CriterionIn] | None = None,
) -> Project:
    if title is not None:
        if not title.strip():
            raise AppError("title_required", "Informe o título do projeto.")
        project.title = title.strip()
    for attr, val in (("team_name", team_name), ("summary", summary), ("location", location)):
        if val is not None:
            setattr(project, attr, val.strip())
    if course_id is not UNSET:
        cid = course_id if isinstance(course_id, int) else None
        _check_course(db, project.event_id, cid)
        project.course_id = cid
    new_version = False
    if criteria is not None:
        criteria = _check_criteria(criteria)
        scheme = current_scheme(db, project)
        same = [(c.label, Decimal(c.weight)) for c in scheme.criteria] == [(c.label, c.weight) for c in criteria]
        if not same:
            if scheme_in_use(db, scheme.id):
                _new_scheme(db, project, criteria)  # history keeps the old version untouched
                new_version = True
            else:
                scheme.criteria.clear()
                db.flush()
                scheme.criteria.extend(
                    Criterion(position=i, label=c.label, weight=c.weight) for i, c in enumerate(criteria)
                )
    audit.record(
        db, actor, "project.update", "project", project.id, event_id=project.event_id, new_criteria_version=new_version
    )
    return project


def rotate_stand_token(db: Session, actor: Principal, project: Project) -> str:
    project.stand_token = new_stand_token(db)
    audit.record(db, actor, "project.rotate_stand_token", "project", project.id, event_id=project.event_id)
    return project.stand_token


def rotate_team_token(db: Session, actor: Principal, project: Project) -> str:
    """Returns the new team token once; only its hash is stored. Old team sessions are revoked."""
    token = new_team_token()
    project.team_token_hash = sha256(token)
    revoke_sessions(db, project_id=project.id)
    audit.record(db, actor, "project.rotate_team_token", "project", project.id, event_id=project.event_id)
    return token


def set_active(db: Session, actor: Principal, project: Project, active: bool) -> Project:
    project.is_active = active
    if not active:
        revoke_sessions(db, project_id=project.id)
    audit.record(
        db,
        actor,
        "project.archive" if not active else "project.restore",
        "project",
        project.id,
        event_id=project.event_id,
    )
    return project


def delete_project(db: Session, actor: Principal, project: Project) -> None:
    """Hard delete only without evaluations (the legacy deleted them; v1 keeps history: archive)."""
    if db.scalar(select(exists().where(Evaluation.project_id == project.id))):
        raise Conflict("project_has_evaluations", "O projeto já tem avaliações: arquive-o em vez de excluir.")
    project.current_scheme_id = None
    db.flush()
    audit.record(
        db, actor, "project.delete", "project", project.id, event_id=project.event_id, project_code=project.code
    )
    db.delete(project)


def get_project(db: Session, event_id: int, project_id: int) -> Project:
    p = db.get(Project, project_id)
    if p is None or p.event_id != event_id:
        raise NotFound("project_not_found", "Projeto não encontrado.")
    return p


def copy_project_into(db: Session, source: Project, event_id: int, course_id: int | None) -> Project:
    """New project in another event: fresh stand token, no team token, current criteria as version 1."""
    p = Project(
        event_id=event_id,
        code=source.code,
        title=source.title,
        team_name=source.team_name,
        summary=source.summary,
        location=source.location,
        course_id=course_id,
        stand_token=new_stand_token(db),
    )
    db.add(p)
    db.flush()
    scheme = current_scheme(db, source)
    _new_scheme(db, p, [CriterionIn(c.label, c.weight) for c in scheme.criteria])
    return p
