"""Legacy import and equivalence of the nine demonstration scenarios with the legacy rules."""

import sqlite3

import pytest
from sqlalchemy import func, select

from app import devseed
from app.database.models import BadgeAward, Evaluation, Event, EventStatus, Passport, PassportStatus
from app.importer.legacy import ImportAborted, import_legacy
from app.modules.ranking.service import ranking

SCENARIOS = list(devseed.CENARIOS)


@pytest.mark.parametrize("name", SCENARIOS)
def test_scenario_import_reconciles(db, name):
    report, _ = devseed.seed(db, name)
    assert report.mismatches == []
    for table, c in report.counts.items():
        assert c["imported"] == c["source"], (table, c)


def test_ranking_scenario_positions(db):
    report, _ = devseed.seed(db, "ranking")
    event = db.get(Event, report.event_id)
    pos = {r.code: r.position for r in ranking(db, event) if r.eligible}
    assert pos == {"P03": 1, "P05": 2, "P08": 2, "P11": 2, "P01": 5, "P06": 6}


def test_selos_scenario_labels(db):
    report, s = devseed.seed(db, "selos")
    from app.modules.gamification.service import badges_for

    expected = {
        "Ativado, sem nenhum selo": set(),
        "Ponte entre cursos": {"primeira", "ponte"},
        "Conheça três sem Pioneiro (mesmo curso)": {"primeira", "conheca3"},
        "Mostra completa (todos)": {
            "primeira",
            "conheca3",
            "explorador",
            "maratonista",
            "ponte",
            "multi",
            "curso",
            "mostra",
        },
    }
    ids = dict(db.execute(select(Passport.code, Passport.id)).all())
    for code, label in s.rotulos.items():
        got = {d.key for d, a in badges_for(db, report.event_id, ids[code]) if a}
        if label.startswith("Pioneiro"):
            assert "pioneiro" in got
        elif label in expected:
            assert got == expected[label], label


def test_onibus_scenario_pauses(db):
    report, s = devseed.seed(db, "onibus")
    from app.modules.evaluations.service import active_alerts_for

    for code, label in s.rotulos.items():
        p = db.scalar(select(Passport).where(Passport.code == code))
        paused = bool(active_alerts_for(db, report.event_id, p.school_id, p.class_id))
        assert paused == label.startswith("BLOQUEADO"), label


def test_dry_run_leaves_nothing(db, tmp_path):
    path = tmp_path / "x.db"
    devseed.build_sqlite("completo", path)
    report = import_legacy(db, path, "dry", "Dry", dry_run=True)
    assert report.dry_run and report.mismatches == [] and report.counts["evaluations"]["imported"] > 0
    assert db.scalar(select(func.count()).select_from(Event)) == 0
    assert db.scalar(select(func.count()).select_from(Evaluation)) == 0


def test_backup_and_source_untouched(db, tmp_path):
    path = tmp_path / "x.db"
    devseed.build_sqlite("inicio", path)
    before = path.read_bytes()
    report = import_legacy(db, path, "bk", "Bk", backup_dir=tmp_path / "backups")
    assert path.read_bytes() == before
    from pathlib import Path

    assert Path(report.backup).read_bytes() == before
    assert any("PIN" in w for w in report.warnings)


def test_orphans_and_invalid_rows_reported(db, tmp_path):
    path = tmp_path / "x.db"
    devseed.build_sqlite("antes-da-mostra", path)
    con = sqlite3.connect(path)
    code = con.execute("SELECT code FROM passports LIMIT 1").fetchone()[0]
    con.execute("INSERT INTO evaluations(passport, project, scores, total) VALUES('MD-GHOST', 'P01', '[3,3,3]', 9)")
    con.execute(
        "INSERT INTO evaluations(passport, project, scores, total) VALUES(?, 'P01', '[true,true,true]', 3)", (code,)
    )
    con.execute("INSERT INTO alerts(school_id, message) VALUES(999, 'x')")
    con.commit()
    con.close()
    report = import_legacy(db, path, "orf", "Orf", allow_mismatch=True)
    assert report.counts["evaluations"] == {"source": 2, "imported": 0}
    assert any("órfã" in w for w in report.warnings) and any("inválidas" in w for w in report.warnings)
    assert report.counts["alerts"] == {"source": 1, "imported": 0}


def test_duplicate_codes_abort(db, tmp_path):
    path = tmp_path / "x.db"
    devseed.build_sqlite("antes-da-mostra", path)
    con = sqlite3.connect(path)
    code = con.execute("SELECT code FROM passports LIMIT 1").fetchone()[0]
    con.execute("INSERT INTO passports(code) VALUES(?)", (code.lower(),))
    con.commit()
    con.close()
    with pytest.raises(ImportAborted):
        import_legacy(db, path, "dup", "Dup")
    assert db.scalar(select(func.count()).select_from(Event)) == 0


def test_legacy_credentials_keep_working(db, tmp_path, client):
    path = tmp_path / "x.db"
    devseed.build_sqlite("inicio", path)
    con = sqlite3.connect(path)
    team = con.execute("SELECT team_token FROM projects WHERE code='P01'").fetchone()[0]
    active = con.execute("SELECT code FROM passports WHERE activated IS NOT NULL LIMIT 1").fetchone()[0]
    con.close()
    import_legacy(db, path, "leg", "Leg", status=EventStatus.OPEN)
    assert client.post("/api/v1/team/session", json={"token": team}).status_code == 200
    assert client.post("/api/v1/visitor/session", json={"code": active}).status_code == 200
    me = client.get("/api/v1/visitor/me").json()
    assert me["status"] == "activated"


def test_import_awards_are_not_duplicated(db):
    devseed.seed(db, "fim-da-mostra")
    dup = db.execute(
        select(BadgeAward.passport_id, BadgeAward.badge_id, func.count())
        .group_by(BadgeAward.passport_id, BadgeAward.badge_id)
        .having(func.count() > 1)
    ).all()
    assert dup == []
    issued = db.scalar(select(func.count()).select_from(Passport).where(Passport.status == PassportStatus.ISSUED))
    assert issued == 0  # every card was handed out in this scenario
