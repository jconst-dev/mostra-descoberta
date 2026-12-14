import json
import logging

import pytest

from app.core.config import Settings
from app.core.logging import JsonFormatter


def test_health(client):
    r = client.get("/api/v1/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert len(r.headers["x-request-id"]) == 16
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'self'" in r.headers["content-security-policy"]


def test_ready_hits_database(client):
    assert client.get("/api/v1/ready").json() == {"status": "ready"}


def test_request_id_propagated(client):
    r = client.get("/api/v1/health", headers={"X-Request-ID": "abc-123-def"})
    assert r.headers["x-request-id"] == "abc-123-def"
    r = client.get("/api/v1/health", headers={"X-Request-ID": "bad id<script>"})
    assert r.headers["x-request-id"] != "bad id<script>"


def test_unknown_route_error_envelope(client):
    r = client.get("/api/v1/nope")
    body = r.json()
    assert r.status_code == 404 and body["error"]["code"] == "not_found"
    assert body["error"]["request_id"] == r.headers["x-request-id"]


def test_untrusted_host_rejected(client):
    assert client.get("/api/v1/health", headers={"Host": "evil.example"}).status_code == 400


def test_body_size_limit(client):
    r = client.post("/api/v1/health", content=b"x" * (70 * 1024), headers={"Content-Type": "application/json"})
    assert r.status_code == 413


def test_production_requires_secure_cookie():
    with pytest.raises(ValueError):
        Settings(environment="production", cookie_secure=False)
    with pytest.raises(ValueError):
        Settings(environment="production", cookie_secure=True, allowed_hosts="*")
    good = dict(
        environment="production",
        cookie_secure=True,
        allowed_hosts="mostra.example.org",
        database_url="postgresql+psycopg://app:s3cret@db/mostra",
        public_base_url="https://mostra.example.org",
    )
    assert Settings(**good).environment == "production"
    with pytest.raises(ValueError, match="sample password"):
        Settings(**{**good, "database_url": "postgresql+psycopg://mostra:mostra@db/mostra"})
    with pytest.raises(ValueError, match="https"):
        Settings(**{**good, "public_base_url": "http://mostra.example.org"})


def test_logs_redact_secrets():
    rec = logging.LogRecord("x", logging.INFO, __file__, 1, "visit MD-ABCDE via EQ-SECRET12", None, None)
    rec.fields = {"token": "abc", "path": "/api/v1/x/MD-ZZZZZ"}
    out = json.loads(JsonFormatter().format(rec))
    assert "MD-ABCDE" not in out["msg"] and "EQ-SECRET12" not in out["msg"]
    assert out["token"] == "[redacted]" and "MD-ZZZZZ" not in out["path"]


def test_admission_caps_inflight_api_requests():
    """Bursts larger than the DB pool queue in the event loop instead of starving the pool."""
    import asyncio

    from app.core.middleware import AdmissionMiddleware

    state = {"now": 0, "peak": 0}

    async def app(scope, receive, send):
        state["now"] += 1
        state["peak"] = max(state["peak"], state["now"])
        await asyncio.sleep(0.01)
        state["now"] -= 1

    mw = AdmissionMiddleware(app, max_inflight=3)

    async def burst():
        api = [mw({"type": "http", "path": "/api/v1/visitor/me"}, None, None) for _ in range(20)]
        await asyncio.gather(*api)
        assert state["peak"] == 3
        state["peak"] = 0
        streams = [mw({"type": "http", "path": "/api/v1/events/1/stream"}, None, None) for _ in range(10)]
        await asyncio.gather(*streams)
        assert state["peak"] == 10  # SSE is exempt

    asyncio.run(burst())
