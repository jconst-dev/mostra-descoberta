"""Raffles among visitors who completed the challenge (legacy policy: one prize per visitor)."""

from __future__ import annotations

import secrets
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.core.errors import Conflict, NotFound
from app.database.models import (
    Evaluation,
    EvaluatorKind,
    Event,
    EventStatus,
    Passport,
    PassportStatus,
    RaffleDraw,
)
from app.modules import audit
from app.modules.auth.principal import Principal

DEFAULT_PICKUP = "Balcão da organização"


def eligible_pool(db: Session, event: Event) -> list[int]:
    """Activated, non-revoked passports with >= challenge goal evaluations and no previous prize."""
    already = select(RaffleDraw.winner_passport_id).where(RaffleDraw.event_id == event.id)
    q = (
        select(Passport.id)
        .join(Evaluation, Evaluation.passport_id == Passport.id)
        .where(
            Passport.event_id == event.id,
            Passport.status == PassportStatus.ACTIVATED,
            Evaluation.evaluator_kind == EvaluatorKind.VISITOR,
            Passport.id.not_in(already),
        )
        .group_by(Passport.id)
        .having(func.count(Evaluation.id) >= event.challenge_goal)
        .order_by(Passport.id)
    )
    return list(db.scalars(q))


def draw(db: Session, actor: Principal, event: Event, prize: str, pickup: str) -> RaffleDraw:
    if event.status not in (EventStatus.OPEN, EventStatus.CLOSED):
        raise Conflict("event_not_running", "Sorteios só podem ser feitos com a mostra aberta ou encerrada.")
    # One draw at a time per event: the pool snapshot and the winner are consistent.
    db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": 8_000_000 + event.id})
    pool = eligible_pool(db, event)
    if not pool:
        raise Conflict(
            "nobody_eligible",
            f"Ninguém pode concorrer: é preciso ter avaliado {event.challenge_goal} projetos "
            "e ainda não ter sido sorteado.",
        )
    winner = secrets.choice(pool)  # CSPRNG
    d = RaffleDraw(
        event_id=event.id,
        prize=prize.strip()[:120],
        pickup=pickup.strip()[:200] or DEFAULT_PICKUP,
        winner_passport_id=winner,
        eligible_count=len(pool),
        eligible_snapshot=pool,
        created_by=actor.user.id if actor.user else None,
    )
    db.add(d)
    db.flush()
    audit.record(
        db, actor, "raffle.draw", "raffle", d.id, event_id=event.id, eligible=len(pool), winner_passport_id=winner
    )
    return d


def _get(db: Session, event: Event, draw_id: int) -> RaffleDraw:
    d = db.scalar(
        select(RaffleDraw)
        .where(RaffleDraw.id == draw_id, RaffleDraw.event_id == event.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if d is None:
        raise NotFound("raffle_not_found", "Sorteio não encontrado.")
    return d


def claim(db: Session, actor: Principal, event: Event, draw_id: int) -> RaffleDraw:
    d = _get(db, event, draw_id)
    if d.claimed_at is not None:
        raise Conflict("already_claimed", "Este prêmio já foi retirado.")
    d.claimed_at = datetime.now(UTC)
    d.claimed_by = actor.user.id if actor.user else None
    audit.record(db, actor, "raffle.claim", "raffle", d.id, event_id=event.id)
    return d


def undo_claim(db: Session, actor: Principal, event: Event, draw_id: int) -> RaffleDraw:
    d = _get(db, event, draw_id)
    if d.claimed_at is None:
        raise Conflict("not_claimed", "Este prêmio ainda não foi retirado.")
    d.claimed_at = None
    d.claimed_by = None
    audit.record(db, actor, "raffle.undo_claim", "raffle", d.id, event_id=event.id)
    return d
