"""Events: lifecycle, settings, memberships, duplication and access guards."""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError, Conflict, NotFound
from app.database.models import (
    BadgeDefinition,
    Course,
    Event,
    EventMembership,
    EventStatus,
    Project,
    Role,
    School,
    SchoolClass,
    User,
)
from app.modules import audit
from app.modules.auth.principal import Principal
from app.modules.gamification.rules import default_badges

TRANSITIONS: dict[EventStatus, set[EventStatus]] = {
    EventStatus.DRAFT: {EventStatus.OPEN, EventStatus.ARCHIVED},
    EventStatus.OPEN: {EventStatus.CLOSED},
    EventStatus.CLOSED: {EventStatus.ARCHIVED},
    EventStatus.ARCHIVED: set(),
}
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SETTINGS_FIELDS = (
    "name",
    "timezone",
    "starts_at",
    "ends_at",
    "challenge_goal",
    "completion_target_pct",
    "ranking_min_evaluations",
    "ranking_min_score",
    "ranking_min_evaluations_for_score",
)
# Fields that change results; frozen once the event is closed.
RESULT_FIELDS = {
    "challenge_goal",
    "ranking_min_evaluations",
    "ranking_min_score",
    "ranking_min_evaluations_for_score",
}


# ----------------------------------------------------------------------------- guards
def get_event(db: Session, principal: Principal, event_id: int, *roles: Role) -> Event:
    """Event visible to the principal, with one of ``roles`` (any membership if none given).

    Events the principal has no link to answer 404, so their existence does not leak.
    """
    event = db.get(Event, event_id)
    if event is None or not _visible(principal, event_id):
        raise NotFound("event_not_found", "Evento não encontrado.")
    if roles:
        principal.require_role(event_id, *roles)
    return event


def _visible(principal: Principal, event_id: int) -> bool:
    if principal.is_superadmin:
        return True
    if principal.user is not None:
        return event_id in principal.roles
    if principal.passport is not None:
        return principal.passport.event_id == event_id
    return principal.project is not None and principal.project.event_id == event_id


def require_editable(event: Event) -> None:
    """Configuration changes are allowed until the event is closed."""
    if event.status in (EventStatus.CLOSED, EventStatus.ARCHIVED):
        raise Conflict("event_closed", "O evento está encerrado: os dados não podem mais ser alterados.")


def require_open(event: Event) -> None:
    if event.status is not EventStatus.OPEN:
        msg = (
            "A mostra ainda não começou."
            if event.status is EventStatus.DRAFT
            else "A mostra foi encerrada: não é mais possível avaliar."
        )
        raise Conflict("event_not_open", msg)


# ----------------------------------------------------------------------------- CRUD
def _validate(data: dict[str, Any]) -> None:
    tz = data.get("timezone")
    if tz is not None:
        try:
            ZoneInfo(tz)
        except (ZoneInfoNotFoundError, ValueError) as e:
            raise AppError("invalid_timezone", "Fuso horário inválido.") from e
    s, e = data.get("starts_at"), data.get("ends_at")
    if s and e and e <= s:
        raise AppError("invalid_dates", "O término deve ser depois do início.")
    score = data.get("ranking_min_score")
    if score is not None and not (Decimal(1) <= Decimal(str(score)) <= Decimal(5)):
        raise AppError("invalid_settings", "A nota mínima deve estar entre 1 e 5.")


def create_event(db: Session, actor: Principal | None, slug: str, name: str, **settings: Any) -> Event:
    if not SLUG.match(slug):
        raise AppError("invalid_slug", "Use apenas letras minúsculas, números e hífens no identificador.")
    if db.scalar(select(Event.id).where(Event.slug == slug)):
        raise Conflict("slug_taken", "Já existe um evento com este identificador.")
    _validate(settings)
    event = Event(slug=slug, name=name, **{k: v for k, v in settings.items() if v is not None})
    db.add(event)
    db.flush()
    for i, b in enumerate(default_badges(event.challenge_goal)):
        db.add(
            BadgeDefinition(
                event_id=event.id,
                key=b.key,
                icon=b.icon,
                name=b.name,
                description=b.description,
                rule=b.rule,
                threshold=b.threshold,
                is_main=b.is_main,
                position=i,
            )
        )
    if actor is not None and actor.user and not actor.is_superadmin:
        db.add(EventMembership(event_id=event.id, user_id=actor.user.id, role=Role.ORGANIZER))
    audit.record(db, actor, "event.create", "event", event.id, event_id=event.id, slug=slug)
    db.flush()
    return event


def list_events(db: Session, principal: Principal) -> list[Event]:
    q = select(Event).order_by(Event.created_at.desc())
    if not principal.is_superadmin:
        q = q.where(Event.id.in_(list(principal.roles)))
    return list(db.scalars(q))


def update_event(db: Session, actor: Principal, event: Event, changes: dict[str, Any]) -> Event:
    changes = {k: v for k, v in changes.items() if k in SETTINGS_FIELDS}
    if event.status in (EventStatus.CLOSED, EventStatus.ARCHIVED) and changes:
        if set(changes) & RESULT_FIELDS:
            raise Conflict("event_closed", "Evento encerrado: as regras de resultado não podem mudar.")
        if event.status is EventStatus.ARCHIVED:
            raise Conflict("event_archived", "Evento arquivado: somente leitura.")
    merged = {k: getattr(event, k) for k in ("starts_at", "ends_at")} | changes
    _validate(merged)
    if "challenge_goal" in changes and changes["challenge_goal"] != event.challenge_goal:
        main = db.scalar(select(BadgeDefinition).where(BadgeDefinition.event_id == event.id, BadgeDefinition.is_main))
        if main is not None:
            main.threshold = changes["challenge_goal"]
            main.description = f"Avalie {changes['challenge_goal']} projetos diferentes."
            main.rule_version += 1
    for k, v in changes.items():
        setattr(event, k, v)
    audit.record(db, actor, "event.update", "event", event.id, event_id=event.id, fields=sorted(changes))
    return event


def change_status(db: Session, actor: Principal, event: Event, new: EventStatus) -> Event:
    if new not in TRANSITIONS[event.status]:
        raise Conflict(
            "invalid_transition",
            f"Não é possível passar de '{event.status.value}' para '{new.value}'.",
        )
    old = event.status
    event.status = new
    audit.record(db, actor, "event.status", "event", event.id, event_id=event.id, old=old.value, new=new.value)
    return event


def set_results_published(db: Session, actor: Principal, event: Event, published: bool) -> Event:
    event.results_published = published
    audit.record(db, actor, "event.results_published", "event", event.id, event_id=event.id, published=published)
    return event


def duplicate_event(db: Session, actor: Principal, source: Event, slug: str, name: str) -> Event:
    """Copies configuration (settings, courses, schools, projects, criteria, badges).

    Never copies passports, evaluations, sessions, memberships, stand or team credentials.
    """
    from app.modules.projects.service import copy_project_into

    fields = {k: getattr(source, k) for k in SETTINGS_FIELDS if k not in ("name", "starts_at", "ends_at")}
    new = create_event(db, actor, slug, name, **fields)
    # create_event seeded default badges; replace them with the source's definitions.
    db.execute(delete(BadgeDefinition).where(BadgeDefinition.event_id == new.id))
    for b in db.scalars(select(BadgeDefinition).where(BadgeDefinition.event_id == source.id)):
        db.add(
            BadgeDefinition(
                event_id=new.id,
                key=b.key,
                icon=b.icon,
                name=b.name,
                description=b.description,
                rule=b.rule,
                threshold=b.threshold,
                is_main=b.is_main,
                position=b.position,
                rule_version=b.rule_version,
            )
        )
    course_map: dict[int, int] = {}
    for c in db.scalars(select(Course).where(Course.event_id == source.id)):
        nc = Course(event_id=new.id, name=c.name)
        db.add(nc)
        db.flush()
        course_map[c.id] = nc.id
    for s in db.scalars(select(School).where(School.event_id == source.id)):
        ns = School(event_id=new.id, name=s.name)
        db.add(ns)
        db.flush()
        for cl in db.scalars(select(SchoolClass).where(SchoolClass.school_id == s.id)):
            db.add(SchoolClass(school_id=ns.id, name=cl.name))
    for p in db.scalars(select(Project).where(Project.event_id == source.id, Project.is_active)):
        copy_project_into(db, p, new.id, course_map.get(p.course_id) if p.course_id else None)
    audit.record(db, actor, "event.duplicate", "event", new.id, event_id=new.id, source_event_id=source.id)
    return new


# ----------------------------------------------------------------------------- memberships
def add_member(
    db: Session, actor: Principal, event: Event, email: str, role: Role, project_id: int | None
) -> EventMembership:
    if role is Role.ORGANIZER and not actor.is_superadmin:
        actor.require_role(event.id, Role.ORGANIZER)
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None:
        raise NotFound("user_not_found", "Nenhum usuário com este e-mail. Peça ao administrador para criá-lo.")
    if role is Role.TEAM:
        if project_id is None:
            raise AppError("project_required", "Informe o projeto da equipe.")
        if db.scalar(select(Project.id).where(Project.id == project_id, Project.event_id == event.id)) is None:
            raise NotFound("project_not_found", "Projeto não encontrado neste evento.")
    else:
        project_id = None
    exists = db.scalar(
        select(EventMembership).where(
            EventMembership.event_id == event.id,
            EventMembership.user_id == user.id,
            EventMembership.role == role,
            EventMembership.project_id.is_(None) if project_id is None else EventMembership.project_id == project_id,
        )
    )
    if exists:
        raise Conflict("membership_exists", "Esta pessoa já tem esse papel no evento.")
    m = EventMembership(event_id=event.id, user_id=user.id, role=role, project_id=project_id)
    db.add(m)
    db.flush()
    audit.record(
        db, actor, "membership.add", "user", user.id, event_id=event.id, role=role.value, project_id=project_id
    )
    return m


def remove_member(db: Session, actor: Principal, event: Event, membership_id: int) -> None:
    m = db.get(EventMembership, membership_id)
    if m is None or m.event_id != event.id:
        raise NotFound("membership_not_found", "Vínculo não encontrado.")
    db.delete(m)
    audit.record(db, actor, "membership.remove", "user", m.user_id, event_id=event.id, role=m.role.value)


def list_members(db: Session, event: Event) -> list[tuple[EventMembership, User]]:
    q = (
        select(EventMembership, User)
        .join(User, User.id == EventMembership.user_id)
        .where(EventMembership.event_id == event.id)
        .order_by(User.display_name, EventMembership.role)
    )
    return [(m, u) for m, u in db.execute(q)]
