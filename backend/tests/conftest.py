"""Backend test fixtures.

Integration tests run against a real PostgreSQL given by ``MD_TEST_DATABASE_URL``
(default: the throwaway container described in docs/development.md). The schema is
created by the Alembic migrations once per session; every test starts from empty tables.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core import config
from app.core.config import Settings
from app.database import session as db_session
from app.main import create_app

TEST_DB = os.environ.get("MD_TEST_DATABASE_URL", "postgresql+psycopg://test:test@127.0.0.1:55432/mostra_test")
BACKEND = Path(__file__).resolve().parents[1]
PASSWORD = "senha-forte-de-teste"


def make_settings(**overrides) -> Settings:
    base = dict(
        environment="test",
        database_url=TEST_DB,
        allowed_hosts="testserver,localhost",
        log_level="WARNING",
        db_pool_size=20,  # concurrency tests need real parallelism through the admission cap
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture(scope="session")
def settings() -> Settings:
    return make_settings()


@pytest.fixture(scope="session", autouse=True)
def _migrated(settings) -> None:
    config.get_settings.cache_clear()
    os.environ["MD_DATABASE_URL"] = TEST_DB
    os.environ["MD_DB_POOL_SIZE"] = "20"
    db_session.get_engine.cache_clear()
    db_session.get_aux_engine.cache_clear()
    db_session.get_sessionmaker.cache_clear()
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.attributes["database_url"] = TEST_DB
    cfg.attributes["configure_logger"] = False
    with db_session.get_engine().begin() as conn:
        conn.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public;"))
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    yield
    with db_session.get_engine().begin() as conn:
        tables = conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname='public' AND tablename <> 'alembic_version'")
        ).scalars()
        conn.execute(text(f"TRUNCATE {', '.join(tables)} RESTART IDENTITY CASCADE"))


@pytest.fixture
def db() -> Iterator[Session]:
    s = db_session.get_sessionmaker()()
    try:
        yield s
    finally:
        s.rollback()
        s.close()


@pytest.fixture
def app(settings):
    return create_app(settings)


class Api:
    """TestClient wrapper that sends the CSRF header taken from the cookie, like the frontend."""

    def __init__(self, app) -> None:
        self.c = TestClient(app)

    def _headers(self, headers):
        h = dict(headers or {})
        csrf = self.c.cookies.get("md_csrf")
        if csrf and "X-CSRF-Token" not in h:
            h["X-CSRF-Token"] = csrf
        return h

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def post(self, url, json=None, headers=None, **kw):
        return self.c.post(url, json=json, headers=self._headers(headers), **kw)

    def patch(self, url, json=None, headers=None, **kw):
        return self.c.patch(url, json=json, headers=self._headers(headers), **kw)

    def put(self, url, json=None, headers=None, **kw):
        return self.c.put(url, json=json, headers=self._headers(headers), **kw)

    def delete(self, url, headers=None, **kw):
        return self.c.delete(url, headers=self._headers(headers), **kw)


@pytest.fixture
def client(app) -> Api:
    return Api(app)


@pytest.fixture
def new_client(app):
    return lambda: Api(app)


@pytest.fixture
def make_user(db):
    from app.modules.auth import service

    def _make(email="org@example.org", superadmin=False, name="Pessoa Teste"):
        u = service.create_user(db, email, name, PASSWORD, superadmin=superadmin)
        db.commit()
        return u

    return _make


def login(api: Api, email: str, password: str = PASSWORD):
    r = api.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return r


@pytest.fixture
def admin_api(make_user, new_client) -> Api:
    make_user("admin@example.org", superadmin=True)
    api = new_client()
    login(api, "admin@example.org")
    return api
