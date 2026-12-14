"""Audit trail of sensitive operations. Never store passwords, tokens or passport codes here."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.database.models import AuditEntry

if TYPE_CHECKING:
    from app.modules.auth.principal import Principal

_FORBIDDEN_KEYS = {"password", "token", "code", "stand_token", "team_token", "csrf", "scores"}


def record(
    db: Session,
    actor: Principal | None,
    action: str,
    target_type: str,
    target_id: object = None,
    event_id: int | None = None,
    **data: Any,
) -> None:
    leaked = _FORBIDDEN_KEYS & data.keys()
    if leaked:
        raise ValueError(f"audit data must not contain secrets: {sorted(leaked)}")
    db.add(
        AuditEntry(
            event_id=event_id,
            actor_user_id=actor.user.id if actor and actor.user else None,
            actor_kind=actor.kind.value if actor else "system",
            action=action,
            target_type=target_type,
            target_id=None if target_id is None else str(target_id),
            data=data,
        )
    )


def purge(db: Session, retention_days: int) -> int:
    """Retention policy: delete entries older than ``retention_days`` (see docs/security.md)."""
    cutoff = datetime.now(UTC) - timedelta(days=retention_days)
    res = db.execute(delete(AuditEntry).where(AuditEntry.created_at < cutoff))
    db.commit()
    return res.rowcount or 0  # type: ignore[attr-defined]
