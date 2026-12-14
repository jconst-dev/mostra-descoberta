"""Per-event change feed persisted in PostgreSQL (source for SSE; survives restarts and
works with several processes). Payloads never carry credentials or passport codes."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.database.models import Audience, FeedItem


def publish(
    db: Session,
    event_id: int,
    topic: str,
    *,
    audience: Audience = Audience.STAFF,
    school_id: int | None = None,
    class_id: int | None = None,
    project_id: int | None = None,
    payload: dict[str, Any] | None = None,
) -> None:
    db.add(
        FeedItem(
            event_id=event_id,
            topic=topic,
            audience=audience,
            school_id=school_id,
            class_id=class_id,
            project_id=project_id,
            payload=payload or {},
        )
    )
