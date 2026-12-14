"""Raffle endpoints (organization)."""

from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.database.models import Passport, RaffleDraw, School, SchoolClass
from app.database.session import get_db
from app.modules.auth.deps import current_user
from app.modules.auth.principal import ORGANIZER, Principal
from app.modules.events.service import get_event
from app.modules.raffles import service

router = APIRouter(prefix="/events/{event_id}/raffles", tags=["raffles"])


class DrawIn(BaseModel):
    prize: str = Field(min_length=1, max_length=120)
    pickup: str = Field(default=service.DEFAULT_PICKUP, max_length=200)


class DrawOut(BaseModel):
    id: int
    prize: str
    pickup: str
    winner_passport_id: int
    winner_code: str
    school: str | None
    school_class: str | None
    eligible_count: int
    created_at: datetime
    claimed_at: datetime | None


class RafflesOut(BaseModel):
    eligible: int
    draws: list[DrawOut]


def _out(db: Session, d: RaffleDraw) -> DrawOut:
    p = db.get(Passport, d.winner_passport_id)
    assert p is not None
    s = db.get(School, p.school_id) if p.school_id else None
    c = db.get(SchoolClass, p.class_id) if p.class_id else None
    return DrawOut(
        id=d.id,
        prize=d.prize,
        pickup=d.pickup,
        winner_passport_id=p.id,
        winner_code=p.code,
        school=s.name if s else None,
        school_class=c.name if c else None,
        eligible_count=d.eligible_count,
        created_at=d.created_at,
        claimed_at=d.claimed_at,
    )


@router.get("", response_model=RafflesOut)
def list_raffles(event_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> RafflesOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    draws = db.scalars(select(RaffleDraw).where(RaffleDraw.event_id == e.id).order_by(RaffleDraw.id.desc()))
    return RafflesOut(eligible=len(service.eligible_pool(db, e)), draws=[_out(db, d) for d in draws])


@router.post("", response_model=DrawOut, status_code=201)
def draw(event_id: int, body: DrawIn, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> DrawOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    d = service.draw(db, p, e, body.prize, body.pickup)
    db.commit()
    return _out(db, d)


@router.post("/{draw_id}/claim", response_model=DrawOut)
def claim(event_id: int, draw_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)) -> DrawOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    d = service.claim(db, p, e, draw_id)
    db.commit()
    return _out(db, d)


@router.delete("/{draw_id}/claim", response_model=DrawOut)
def undo_claim(
    event_id: int, draw_id: int, db: Session = Depends(get_db), p: Principal = Depends(current_user)
) -> DrawOut:
    e = get_event(db, p, event_id, *ORGANIZER)
    d = service.undo_claim(db, p, e, draw_id)
    db.commit()
    return _out(db, d)
