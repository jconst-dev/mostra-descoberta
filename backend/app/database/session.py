"""Engine and session factory. One transaction per request via ``get_db``."""

from __future__ import annotations

from collections.abc import Iterator
from functools import lru_cache

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings


@lru_cache
def get_engine() -> Engine:
    s = get_settings()
    return create_engine(s.database_url, pool_pre_ping=True, pool_size=s.db_pool_size, max_overflow=s.db_max_overflow)


@lru_cache
def get_aux_engine() -> Engine:
    """Small separate pool for short autonomous writes (rate-limit counters) made while a request
    already holds a connection from the main pool, so the two never wait on each other."""
    return create_engine(get_settings().database_url, pool_pre_ping=True, pool_size=2, max_overflow=4)


@lru_cache
def get_sessionmaker() -> sessionmaker[Session]:
    return sessionmaker(bind=get_engine(), expire_on_commit=False, autoflush=False)


def get_db() -> Iterator[Session]:
    """Request-scoped session. Services commit explicitly before returning; anything left
    uncommitted (errors included) is rolled back here."""
    db = get_sessionmaker()()
    try:
        yield db
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()
