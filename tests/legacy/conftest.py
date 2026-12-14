"""Fixtures for characterization tests of the legacy server (server.py / seed.py).

Every test runs against a fresh SQLite file in a temporary directory: the real
``mostra.db`` in the repository root is never opened.
"""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "legacy"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import seed as legacy_seed  # noqa: E402
import server as legacy  # noqa: E402

DEFAULT_PIN = "2026"


@pytest.fixture
def db_path(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    monkeypatch.setattr(legacy, "DB_PATH", str(path))
    monkeypatch.setattr(legacy, "ADMIN_PIN", DEFAULT_PIN)
    legacy.reservas.clear()
    yield path
    legacy.reservas.clear()


class Client:
    def __init__(self, base: str):
        self.base = base

    def request(self, method: str, path: str, body=None, pin: str | None = None, raw: bytes | None = None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("Content-Type", "application/json")
        if pin is not None:
            req.add_header("X-Admin-Pin", pin)
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                payload = r.read()
                status = r.status
        except urllib.error.HTTPError as e:
            payload = e.read()
            status = e.code
        try:
            return status, json.loads(payload)
        except ValueError:
            return status, payload.decode()

    def get(self, path, **kw):
        return self.request("GET", path, **kw)

    def post(self, path, body=None, **kw):
        return self.request("POST", path, body if body is not None else {}, **kw)

    def delete(self, path, **kw):
        return self.request("DELETE", path, **kw)


@pytest.fixture
def server(db_path):
    """Legacy server on an ephemeral port with the init_db demo data (4 projects)."""
    legacy.init_db()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), legacy.Handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield Client(f"http://127.0.0.1:{httpd.server_address[1]}")
    httpd.shutdown()
    httpd.server_close()


@pytest.fixture
def con(db_path):
    legacy.init_db()
    c = sqlite3.connect(db_path)
    c.row_factory = sqlite3.Row
    yield c
    c.close()


def build_scenario(db_path: Path, name: str):
    """Run a seed.py scenario into the temporary database (same steps as seed.main)."""
    con, _pin = legacy_seed.recriar_banco(reset_pin=True)
    s = legacy_seed.Seed(con)
    with con:
        legacy_seed.CENARIOS[name](s)
        s.gravar()
        for k, v in legacy.DEFAULT_SETTINGS.items():
            con.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, v))
    return con, s


@pytest.fixture
def scenario(db_path):
    opened = []

    def _make(name):
        con, s = build_scenario(db_path, name)
        opened.append(con)
        return con, s

    yield _make
    for c in opened:
        c.close()


def legacy_rank(projects: list[dict]) -> list[dict]:
    """Python transcription of ``ranking()`` in static/admin.html (lines ~477-482).

    Eligible projects sorted by rounded ``media_geral`` desc, then ``avaliacoes`` desc;
    equal ``media_geral`` shares the position (competition ranking: 1, 1, 1, 4).
    """
    elig = sorted((p for p in projects if p["elegivel"]),
                  key=lambda p: (-p["media_geral"], -p["avaliacoes"]))
    out, pos, last = [], 0, None
    for i, p in enumerate(elig):
        if p["media_geral"] != last:
            pos, last = i + 1, p["media_geral"]
        out.append({**p, "pos": pos})
    return out
