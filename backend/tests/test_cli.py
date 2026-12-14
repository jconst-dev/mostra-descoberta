"""Operational CLI: bootstrap, retention, import and demo seeding guards."""

import io
import json
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app import cli, devseed
from app.core import config
from app.database.models import AuditEntry, Event, User
from app.modules import audit


def test_create_admin_from_stdin(db, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("uma-senha-bem-longa\n"))
    assert cli.main(["create-admin", "--email", "root@example.org", "--name", "Root", "--password-stdin"]) == 0
    assert "root@example.org" in capsys.readouterr().out
    assert db.scalar(select(User.is_superadmin).where(User.email == "root@example.org")) is True


def test_create_admin_rejects_weak_password_and_duplicates(db, monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", io.StringIO("curta\n"))
    assert cli.main(["create-admin", "--email", "a@example.org", "--name", "A", "--password-stdin"]) == 1
    monkeypatch.setattr(sys, "stdin", io.StringIO("uma-senha-bem-longa\n"))
    assert cli.main(["create-admin", "--email", "a@example.org", "--name", "A", "--password-stdin"]) == 0
    monkeypatch.setattr(sys, "stdin", io.StringIO("uma-senha-bem-longa\n"))
    assert cli.main(["create-admin", "--email", "a@example.org", "--name", "A", "--password-stdin"]) == 1
    assert db.scalar(select(func.count()).select_from(User)) == 1


def test_audit_refuses_secrets(db):
    with pytest.raises(ValueError, match="secrets"):
        audit.record(db, None, "x", "passport", 1, code="MD-ABCDEFGH")
    with pytest.raises(ValueError):
        audit.record(db, None, "x", "user", 1, password="p")


def test_purge_applies_retention(db, capsys):
    audit.record(db, None, "old.action", "event", 1)
    audit.record(db, None, "new.action", "event", 2)
    db.commit()
    old = db.scalar(select(AuditEntry).where(AuditEntry.action == "old.action"))
    assert old is not None
    old.created_at = datetime.now(UTC) - timedelta(days=400)
    db.commit()
    assert cli.main(["purge", "--audit-retention-days", "365"]) == 0
    assert "auditoria removida: 1" in capsys.readouterr().out
    db.expire_all()
    assert db.scalars(select(AuditEntry.action)).all() == ["new.action"]


def test_import_legacy_dry_run_and_abort(db, tmp_path, capsys):
    src = tmp_path / "mostra.db"
    devseed.build_sqlite("completo", src)
    assert cli.main(["import-legacy", str(src), "--slug", "legado", "--name", "Legado", "--dry-run"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mismatches"] == [] and report["dry_run"] is True
    assert db.scalar(select(func.count()).select_from(Event)) == 0
    assert cli.main(["import-legacy", str(tmp_path / "missing.db"), "--slug", "x", "--name", "X"]) == 1


def test_seed_demo_blocked_in_production(monkeypatch, capsys):
    monkeypatch.setattr(config, "get_settings", lambda: SimpleNamespace(environment="production"))
    assert cli.main(["seed-demo", "completo"]) == 2
    assert "produção" in capsys.readouterr().err


def test_seed_demo_unknown_and_valid(db, capsys):
    assert cli.main(["seed-demo", "nao-existe"]) == 1
    assert cli.main(["seed-demo", "inicio", "--slug", "demo-x"]) == 0
    assert "reconciliação: ok" in capsys.readouterr().out
    assert db.scalar(select(Event.slug)) == "demo-x"
