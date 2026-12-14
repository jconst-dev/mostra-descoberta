"""Passports: issue, reserve, deliver, activate, revoke.

States: issued -> delivered -> activated; any non-revoked state -> revoked.
"Reserved" is not a state of the card but a persistent, expiring lock held by one staff
session while the card is being handed out.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, func, or_, select, text
from sqlalchemy.orm import Session

from app.core import ratelimit
from app.core.config import Settings
from app.core.errors import AppError, Conflict, Forbidden, NotFound
from app.core.security import normalize_code, random_code
from app.database.models import (
    Event,
    EventStatus,
    Passport,
    PassportReservation,
    PassportStatus,
    School,
    SchoolClass,
    SessionKind,
)
from app.modules import audit
from app.modules.auth.principal import ORGANIZER as _ORG
from app.modules.auth.principal import Principal
from app.modules.auth.service import IssuedSession, create_session, revoke_sessions

CODE_LENGTH = 8  # MD-XXXXXXXX: 40 bits; legacy MD-XXXXX codes remain valid
MAX_BATCH = 500
RESERVATION_SECONDS = 180  # same as the legacy


def _now() -> datetime:
    return datetime.now(UTC)


def new_code(db: Session) -> str:
    while True:
        c = random_code(CODE_LENGTH, prefix="MD-")
        if db.scalar(select(Passport.id).where(Passport.code == c)) is None:
            return c


def issue(db: Session, actor: Principal, event: Event, quantity: int) -> list[Passport]:
    if not 1 <= quantity <= MAX_BATCH:
        raise AppError("invalid_quantity", f"Emita de 1 a {MAX_BATCH} passaportes por vez.")
    out = [Passport(event_id=event.id, code=new_code(db)) for _ in range(quantity)]
    db.add_all(out)
    db.flush()
    audit.record(db, actor, "passport.issue", "event", event.id, event_id=event.id, quantity=quantity)
    return out


def get(db: Session, event_id: int, passport_id: int, *, lock: bool = False) -> Passport:
    q = select(Passport).where(Passport.id == passport_id, Passport.event_id == event_id)
    p = db.scalar(q.with_for_update().execution_options(populate_existing=True) if lock else q)
    if p is None:
        raise NotFound("passport_not_found", "Passaporte não encontrado.")
    return p


def find_by_code(db: Session, event_id: int, code: str) -> Passport:
    p = db.scalar(select(Passport).where(Passport.code == normalize_code(code), Passport.event_id == event_id))
    if p is None:
        raise NotFound("passport_not_found", "Passaporte não encontrado.")
    return p


def active_reservation(db: Session, passport_id: int) -> PassportReservation | None:
    r = db.get(PassportReservation, passport_id)
    return r if r is not None and r.expires_at > _now() else None


# ----------------------------------------------------------------------------- reservation
_ACQUIRE = text("""
INSERT INTO passport_reservations(passport_id, holder_user_id, holder_session_id, expires_at, created_at)
VALUES (:pid, :uid, :sid, :exp, :now)
ON CONFLICT (passport_id) DO UPDATE
  SET holder_user_id = EXCLUDED.holder_user_id, holder_session_id = EXCLUDED.holder_session_id,
      expires_at = EXCLUDED.expires_at, created_at = EXCLUDED.created_at
  WHERE passport_reservations.expires_at <= :now
     OR passport_reservations.holder_session_id = EXCLUDED.holder_session_id
RETURNING passport_id
""")


def reserve(db: Session, actor: Principal, passport: Passport) -> PassportReservation:
    """Atomic: succeeds if free, expired, or already held by this session (renewal)."""
    if passport.status is not PassportStatus.ISSUED:
        raise Conflict("passport_in_use", "Este passaporte já foi entregue.")
    assert actor.user is not None
    now = _now()
    got = db.execute(
        _ACQUIRE,
        {
            "pid": passport.id,
            "uid": actor.user.id,
            "sid": actor.session.id,
            "exp": now + timedelta(seconds=RESERVATION_SECONDS),
            "now": now,
        },
    ).scalar()
    if got is None:
        raise Conflict("passport_reserved", "Este passaporte está sendo entregue em outro atendimento.")
    res = db.get(PassportReservation, passport.id)
    assert res is not None
    db.refresh(res)
    return res


def reserve_next(db: Session, actor: Principal, event: Event) -> tuple[Passport, PassportReservation]:
    """Next free card in issue order; SKIP LOCKED keeps concurrent attendants apart."""
    now = _now()
    q = (
        select(Passport)
        .outerjoin(PassportReservation, PassportReservation.passport_id == Passport.id)
        .where(
            Passport.event_id == event.id,
            Passport.status == PassportStatus.ISSUED,
            or_(PassportReservation.passport_id.is_(None), PassportReservation.expires_at <= now),
        )
        .order_by(Passport.created_at, Passport.id)
        .limit(1)
        .with_for_update(of=Passport, skip_locked=True)
        .execution_options(populate_existing=True)
    )
    p = db.scalar(q)
    if p is None:
        raise Conflict("no_passports", "Não há passaportes disponíveis. Emita mais passaportes.")
    return p, reserve(db, actor, p)


def release(db: Session, actor: Principal, passport: Passport) -> None:
    res = db.get(PassportReservation, passport.id)
    if res is None:
        return
    if res.holder_session_id != actor.session.id and not actor.has_role(passport.event_id, *_ORG):
        raise Forbidden("not_reservation_holder", "A reserva pertence a outro atendimento.")
    db.delete(res)


# ----------------------------------------------------------------------------- delivery / profile
def _resolve_profile(
    db: Session, event_id: int, school_id: int | None, class_id: int | None
) -> tuple[int | None, int | None]:
    """Legacy rules: free visitor, or school (+class). If the school has several classes one must be
    chosen; with exactly one it is chosen automatically."""
    if school_id is None:
        if class_id is not None:
            raise AppError("school_required", "Selecione a escola.")
        return None, None
    school = db.scalar(select(School).where(School.id == school_id, School.event_id == event_id))
    if school is None:
        raise AppError("school_not_found", "Escola não encontrada.")
    classes = list(db.scalars(select(SchoolClass.id).where(SchoolClass.school_id == school.id)))
    if class_id is not None:
        if class_id not in classes:
            raise AppError("class_not_in_school", "Turma não pertence a essa escola.")
        return school.id, class_id
    if len(classes) > 1:
        raise AppError("class_required", "Essa escola tem mais de uma turma: selecione a turma.")
    return school.id, classes[0] if classes else None


def deliver(db: Session, actor: Principal, passport: Passport, school_id: int | None, class_id: int | None) -> Passport:
    passport = get(db, passport.event_id, passport.id, lock=True)
    if passport.status is not PassportStatus.ISSUED:
        raise Conflict("passport_in_use", "Este passaporte já foi entregue.")
    res = active_reservation(db, passport.id)
    if res is not None and res.holder_session_id != actor.session.id:
        raise Conflict("passport_reserved", "Este passaporte está sendo entregue em outro atendimento.")
    passport.school_id, passport.class_id = _resolve_profile(db, passport.event_id, school_id, class_id)
    passport.status = PassportStatus.DELIVERED
    passport.delivered_at = _now()
    if res is not None:
        db.delete(res)
    db.flush()
    audit.record(
        db,
        actor,
        "passport.deliver",
        "passport",
        passport.id,
        event_id=passport.event_id,
        school_id=passport.school_id,
        class_id=passport.class_id,
    )
    return passport


def set_profile(
    db: Session, actor: Principal, passport: Passport, school_id: int | None, class_id: int | None
) -> Passport:
    if passport.status in (PassportStatus.ISSUED, PassportStatus.REVOKED):
        raise Conflict("invalid_state", "Só é possível alterar o perfil de passaportes entregues.")
    passport.school_id, passport.class_id = _resolve_profile(db, passport.event_id, school_id, class_id)
    audit.record(
        db,
        actor,
        "passport.profile",
        "passport",
        passport.id,
        event_id=passport.event_id,
        school_id=passport.school_id,
        class_id=passport.class_id,
    )
    return passport


def revoke(db: Session, actor: Principal, passport: Passport, reason: str) -> Passport:
    if passport.status is PassportStatus.REVOKED:
        return passport
    passport.status = PassportStatus.REVOKED
    passport.revoked_at = _now()
    revoke_sessions(db, passport_id=passport.id)
    res = db.get(PassportReservation, passport.id)
    if res is not None:
        db.delete(res)
    audit.record(db, actor, "passport.revoke", "passport", passport.id, event_id=passport.event_id, reason=reason[:200])
    return passport


# ----------------------------------------------------------------------------- visitor activation
def activate(db: Session, settings: Settings, code: str, client_ip: str) -> tuple[Passport, IssuedSession]:
    """Visitor exchanges the card code for a session. Idempotent for an activated card."""
    # Only wrong codes count: many valid activations share one IP behind school or venue Wi-Fi.
    key, limit, window = f"passport:{client_ip}", settings.login_rate_limit * 3, settings.login_rate_window_seconds
    ratelimit.guard(key, limit, window)
    p = db.scalar(
        select(Passport)
        .where(Passport.code == normalize_code(code))
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if p is None:
        ratelimit.hit(key, limit, window)
        raise NotFound("passport_not_found", "Passaporte não encontrado. Confira o código do cartão.")
    if p.status is PassportStatus.REVOKED:
        raise Forbidden("passport_revoked", "Este passaporte foi cancelado. Procure a organização.")
    if p.status is PassportStatus.ISSUED:
        raise Conflict("passport_not_delivered", "Este passaporte ainda não foi entregue. Procure o atendimento.")
    event = db.get(Event, p.event_id)
    assert event is not None
    if event.status is EventStatus.ARCHIVED:
        raise Conflict("event_archived", "Este evento foi arquivado.")
    if p.status is PassportStatus.DELIVERED:
        p.status = PassportStatus.ACTIVATED
        p.activated_at = _now()
        audit.record(db, None, "passport.activate", "passport", p.id, event_id=p.event_id)
    issued = create_session(db, SessionKind.VISITOR, timedelta(days=settings.visitor_session_ttl_days), passport=p)
    return p, issued


# ----------------------------------------------------------------------------- listing
def list_passports(
    db: Session,
    event_id: int,
    *,
    status: PassportStatus | None = None,
    school_id: int | None = None,
    reserved: bool | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> tuple[list[tuple[Passport, PassportReservation | None]], int]:
    now = _now()
    res_join = and_(PassportReservation.passport_id == Passport.id, PassportReservation.expires_at > now)
    base = (
        select(Passport, PassportReservation)
        .outerjoin(PassportReservation, res_join)
        .where(Passport.event_id == event_id)
    )
    if status is not None:
        base = base.where(Passport.status == status)
    if school_id is not None:
        base = base.where(Passport.school_id == school_id)
    if reserved is not None:
        base = base.where(
            PassportReservation.passport_id.isnot(None) if reserved else PassportReservation.passport_id.is_(None)
        )
    if q:
        base = base.where(Passport.code.ilike(f"%{normalize_code(q)}%"))
    total = db.scalar(select(func.count()).select_from(base.subquery())) or 0
    rows = db.execute(base.order_by(Passport.created_at.desc(), Passport.id.desc()).limit(limit).offset(offset))
    return [(p, r) for p, r in rows], total
