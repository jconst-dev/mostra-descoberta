"""Badge awarding: transactional and idempotent; awards are permanent once granted."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database.models import (
    BadgeAward,
    BadgeDefinition,
    Evaluation,
    EvaluatorKind,
    Event,
    Passport,
    Project,
)
from app.modules.gamification.rules import VisitFacts, earned


def evaluated_projects(db: Session, passport_id: int) -> frozenset[int]:
    q = select(Evaluation.project_id).where(
        Evaluation.passport_id == passport_id, Evaluation.evaluator_kind == EvaluatorKind.VISITOR
    )
    return frozenset(db.scalars(q))


def _mark_completion(db: Session, event: Event, passport: Passport, n: int, at: datetime | None = None) -> None:
    """Records when the passport reached the challenge goal. An advisory lock per event serializes
    completions so the pioneer order is total, like the legacy ordering by evaluation id."""
    if passport.challenge_completed_at is not None or n < event.challenge_goal:
        return
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 7_000_000 + event.id})
    passport.challenge_completed_at = at or datetime.now(UTC)
    db.flush()


def completion_rank(db: Session, passport: Passport) -> int | None:
    if passport.challenge_completed_at is None:
        return None
    q = select(func.count()).where(
        Passport.event_id == passport.event_id,
        Passport.challenge_completed_at.isnot(None),
        (Passport.challenge_completed_at < passport.challenge_completed_at)
        | ((Passport.challenge_completed_at == passport.challenge_completed_at) & (Passport.id <= passport.id)),
    )
    return db.scalar(q)


def award(
    db: Session, event: Event, passport: Passport, evaluation_id: int | None, at: datetime | None = None
) -> list[BadgeDefinition]:
    """Grants every newly earned badge; returns the new ones (in display order).

    ``at`` is only given by the legacy importer, to replay history with its original times."""
    done = evaluated_projects(db, passport.id)
    _mark_completion(db, event, passport, len(done), at)
    course_of = dict(
        db.execute(select(Project.id, Project.course_id).where(Project.event_id == event.id, Project.is_active)).all()
    )
    facts = VisitFacts(evaluated=done, course_of=course_of, completed_rank=completion_rank(db, passport))
    owned = set(db.scalars(select(BadgeAward.badge_id).where(BadgeAward.passport_id == passport.id)))
    new: list[BadgeDefinition] = []
    defs = db.scalars(
        select(BadgeDefinition).where(BadgeDefinition.event_id == event.id).order_by(BadgeDefinition.position)
    )
    for d in defs:
        if d.id in owned or not earned(d.rule, d.threshold, facts):
            continue
        stmt = (
            insert(BadgeAward)
            .values(
                passport_id=passport.id, badge_id=d.id, evaluation_id=evaluation_id, awarded_at=at or datetime.now(UTC)
            )
            .on_conflict_do_nothing()
            .returning(BadgeAward.badge_id)
        )
        if db.execute(stmt).scalar() is not None:
            new.append(d)
    return new


def badges_for(db: Session, event_id: int, passport_id: int) -> list[tuple[BadgeDefinition, BadgeAward | None]]:
    q = (
        select(BadgeDefinition, BadgeAward)
        .outerjoin(BadgeAward, (BadgeAward.badge_id == BadgeDefinition.id) & (BadgeAward.passport_id == passport_id))
        .where(BadgeDefinition.event_id == event_id)
        .order_by(BadgeDefinition.position)
    )
    return [(d, a) for d, a in db.execute(q)]
