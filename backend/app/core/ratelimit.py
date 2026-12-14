"""Fixed-window rate limiter stored in PostgreSQL, so it holds across processes and restarts.

Counters are written in their own transaction: a failed login still counts even
though the request's transaction is rolled back.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from app.core.errors import AppError
from app.database.session import get_aux_engine as get_engine

_UPSERT = text("""
INSERT INTO rate_limit_buckets(key, window_start, count) VALUES (:key, :now, 1)
ON CONFLICT (key) DO UPDATE SET
  count = CASE WHEN rate_limit_buckets.window_start < :cutoff THEN 1 ELSE rate_limit_buckets.count + 1 END,
  window_start = CASE WHEN rate_limit_buckets.window_start < :cutoff THEN :now
                      ELSE rate_limit_buckets.window_start END
RETURNING count, window_start
""")


class RateLimited(AppError):
    status_code = 429


def hit(key: str, limit: int, window_seconds: int) -> None:
    """Count one attempt for ``key``; raise 429 once more than ``limit`` happen in the window."""
    now = datetime.now(UTC)
    with get_engine().begin() as conn:
        count, start = conn.execute(
            _UPSERT, {"key": key[:200], "now": now, "cutoff": now - timedelta(seconds=window_seconds)}
        ).one()
    if count > limit:
        retry = max(1, int((start + timedelta(seconds=window_seconds) - now).total_seconds()))
        raise RateLimited(
            "rate_limited",
            "Muitas tentativas. Aguarde alguns minutos e tente novamente.",
            details={"retry_after_seconds": retry},
        )


def guard(key: str, limit: int, window_seconds: int) -> None:
    """Refuse without counting when ``key`` already used its budget (pair with ``hit`` on failures only)."""
    now = datetime.now(UTC)
    with get_engine().connect() as conn:
        row = conn.execute(
            text("SELECT count, window_start FROM rate_limit_buckets WHERE key = :key AND window_start >= :cutoff"),
            {"key": key[:200], "cutoff": now - timedelta(seconds=window_seconds)},
        ).one_or_none()
    if row is not None and row[0] >= limit:
        retry = max(1, int((row[1] + timedelta(seconds=window_seconds) - now).total_seconds()))
        raise RateLimited(
            "rate_limited",
            "Muitas tentativas. Aguarde alguns minutos e tente novamente.",
            details={"retry_after_seconds": retry},
        )


def reset(key: str) -> None:
    with get_engine().begin() as conn:
        conn.execute(text("DELETE FROM rate_limit_buckets WHERE key = :key"), {"key": key[:200]})


def purge_expired(older_than: timedelta = timedelta(days=1)) -> int:
    with get_engine().begin() as conn:
        res = conn.execute(
            text("DELETE FROM rate_limit_buckets WHERE window_start < :t"), {"t": datetime.now(UTC) - older_than}
        )
        return res.rowcount or 0
