import io
import json
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update

from app.cli import main as cli_main
from app.core.security import sha256
from app.database.models import AuditEntry, AuthSession, User
from tests.conftest import PASSWORD, login, make_settings


def test_login_sets_httponly_session_and_csrf(make_user, client):
    make_user()
    r = login(client, "ORG@example.org ")  # normalised
    cookies = r.headers.get_list("set-cookie")
    session = next(c for c in cookies if c.startswith("md_session="))
    csrf = next(c for c in cookies if c.startswith("md_csrf="))
    assert "HttpOnly" in session and "SameSite=lax" in session
    assert "HttpOnly" not in csrf and "SameSite=strict" in csrf
    assert r.json()["kind"] == "user" and r.json()["user"]["email"] == "org@example.org"
    assert client.get("/api/v1/auth/me").json()["user"]["email"] == "org@example.org"


def test_session_token_stored_hashed(make_user, client, db):
    make_user()
    login(client, "org@example.org")
    token = client.c.cookies.get("md_session")
    rows = db.scalars(select(AuthSession)).all()
    assert len(rows) == 1 and rows[0].token_hash == sha256(token) and token not in rows[0].token_hash


def test_invalid_credentials_same_message(make_user, client):
    make_user()
    a = client.post("/api/v1/auth/login", json={"email": "org@example.org", "password": "errada-errada"})
    b = client.post("/api/v1/auth/login", json={"email": "nobody@example.org", "password": "errada-errada"})
    assert a.status_code == b.status_code == 401
    assert a.json()["error"]["message"] == b.json()["error"]["message"]


def test_inactive_user_cannot_login(make_user, client, db):
    u = make_user()
    db.execute(update(User).where(User.id == u.id).values(is_active=False))
    db.commit()
    assert client.post("/api/v1/auth/login", json={"email": u.email, "password": PASSWORD}).status_code == 401


def test_rate_limit_login(make_user, client):
    make_user()
    for _ in range(10):
        assert client.post("/api/v1/auth/login", json={"email": "org@example.org", "password": "x"}).status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": "org@example.org", "password": PASSWORD})
    assert r.status_code == 429 and r.json()["error"]["details"]["retry_after_seconds"] > 0


def test_unauthenticated_and_logout(make_user, client):
    assert client.get("/api/v1/auth/me").status_code == 401
    make_user()
    login(client, "org@example.org")
    old = client.c.cookies.get("md_session")
    assert client.post("/api/v1/auth/logout").status_code == 204
    client.c.cookies.set("md_session", old)  # replaying the old cookie does not work
    assert client.get("/api/v1/auth/me").status_code == 401


def test_session_expiry(make_user, client, db):
    make_user()
    login(client, "org@example.org")
    db.execute(update(AuthSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
    db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_login_rotates_session(make_user, client, db):
    make_user()
    login(client, "org@example.org")
    first = client.c.cookies.get("md_session")
    login(client, "org@example.org")
    assert client.c.cookies.get("md_session") != first
    revoked = db.scalar(select(AuthSession).where(AuthSession.token_hash == sha256(first)))
    assert revoked.revoked_at is not None


def test_successful_login_is_audited_without_secrets(make_user, client, db):
    from app.database.models import AuditEntry

    user = make_user()
    login(client, "org@example.org")
    entry = db.scalar(select(AuditEntry).where(AuditEntry.action == "auth.login"))
    assert entry is not None and entry.actor_user_id == user.id and entry.actor_kind == "user"
    assert "password" not in (entry.data or {})


def test_csrf_required_for_mutations(make_user, client):
    make_user("root@example.org", superadmin=True)
    login(client, "root@example.org")
    body = {"email": "x@example.org", "display_name": "X", "password": PASSWORD}
    r = client.c.post("/api/v1/users", json=body)  # raw client: no CSRF header
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_failed"
    r = client.c.post("/api/v1/users", json=body, headers={"X-CSRF-Token": "forged"})
    assert r.status_code == 403
    assert client.post("/api/v1/users", json=body).status_code == 201


def test_foreign_origin_rejected(make_user, client):
    make_user("root@example.org", superadmin=True)
    login(client, "root@example.org")
    body = {"email": "x@example.org", "display_name": "X", "password": PASSWORD}
    r = client.post("/api/v1/users", json=body, headers={"Origin": "https://evil.example"})
    assert r.status_code == 403 and r.json()["error"]["code"] == "bad_origin"
    assert client.post("/api/v1/users", json=body, headers={"Origin": "http://testserver"}).status_code == 201


def test_vertical_access_control(make_user, new_client):
    make_user("org@example.org")
    api = new_client()
    login(api, "org@example.org")
    assert api.get("/api/v1/users").status_code == 403
    r = api.post("/api/v1/users", json={"email": "x@example.org", "display_name": "X", "password": PASSWORD})
    assert r.status_code == 403


def test_weak_password_and_duplicate_email(admin_api):
    r = admin_api.post("/api/v1/users", json={"email": "a@example.org", "display_name": "A", "password": "curta"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "weak_password"
    body = {"email": "a@example.org", "display_name": "A", "password": PASSWORD}
    assert admin_api.post("/api/v1/users", json=body).status_code == 201
    assert admin_api.post("/api/v1/users", json=body).status_code == 409


def test_deactivation_revokes_sessions(admin_api, make_user, new_client):
    u = make_user("org@example.org")
    api = new_client()
    login(api, "org@example.org")
    assert admin_api.patch(f"/api/v1/users/{u.id}", json={"is_active": False}).status_code == 200
    assert api.get("/api/v1/auth/me").status_code == 401


def test_password_change_revokes_other_sessions(make_user, new_client):
    make_user()
    a, b = new_client(), new_client()
    login(a, "org@example.org")
    login(b, "org@example.org")
    new = "outra-senha-bem-forte"
    r = a.post("/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": new})
    assert r.status_code == 204
    assert a.get("/api/v1/auth/me").status_code == 200
    assert b.get("/api/v1/auth/me").status_code == 401
    login(new_client(), "org@example.org", new)


def test_audit_without_secrets(make_user, client, db):
    make_user()
    login(client, "org@example.org")
    entries = db.scalars(select(AuditEntry)).all()
    assert [e.action for e in entries] == ["user.create", "auth.login"]
    dumped = json.dumps([e.data for e in entries])
    assert PASSWORD not in dumped and client.c.cookies.get("md_session") not in dumped


def test_secrets_absent_from_logs(make_user, client, caplog):
    make_user()
    with caplog.at_level(logging.INFO):
        login(client, "org@example.org")
        client.get("/api/v1/auth/me")
    text = "\n".join(r.getMessage() + str(getattr(r, "fields", "")) for r in caplog.records)
    assert PASSWORD not in text
    assert client.c.cookies.get("md_session") not in text


def test_cli_create_admin_reads_password_from_stdin(monkeypatch, db, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert cli_main(["create-admin", "--email", "boot@example.org", "--name", "Boot", "--password-stdin"]) == 0
    user = db.scalar(select(User).where(User.email == "boot@example.org"))
    assert user.is_superadmin and user.password_hash.startswith("$argon2id$")
    monkeypatch.setattr("sys.stdin", io.StringIO("curta\n"))
    assert cli_main(["create-admin", "--email", "b2@example.org", "--name", "B", "--password-stdin"]) == 1


def test_secure_cookie_flag_in_https_config(make_user, new_client):
    from fastapi.testclient import TestClient

    from app.main import create_app

    make_user()
    app = create_app(make_settings(cookie_secure=True))
    c = TestClient(app, base_url="https://testserver")
    r = c.post("/api/v1/auth/login", json={"email": "org@example.org", "password": PASSWORD})
    assert all("Secure" in h for h in r.headers.get_list("set-cookie"))
    assert "strict-transport-security" in r.headers
