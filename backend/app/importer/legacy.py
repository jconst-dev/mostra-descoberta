"""Import a legacy ``mostra.db`` (SQLite) into a new v1 event, in one transaction.

* the source is opened read-only and can be copied to a backup directory first (with SHA-256);
* ``dry_run`` performs the whole import and reconciliation, then rolls back;
* orphans and invalid rows are skipped and reported; duplicate codes abort the import;
* the admin PIN is never imported: create administrators with ``python -m app.cli create-admin``;
* legacy stand tokens and team links keep working (team token stored hashed); rotation is advised.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import normalize_code, sha256
from app.database.models import (
    Alert,
    Course,
    EvaluationScheme,
    Event,
    EventStatus,
    Passport,
    PassportStatus,
    Project,
    RaffleDraw,
    School,
    SchoolClass,
)
from app.importer import legacy_rules
from app.modules import audit
from app.modules.evaluations.service import _insert
from app.modules.events.service import create_event
from app.modules.gamification.service import award, badges_for
from app.modules.projects.service import CriterionIn, _new_scheme, new_stand_token
from app.modules.ranking.service import ranking


class ImportAborted(Exception):
    pass


@dataclass
class Report:
    source: str
    source_sha256: str
    dry_run: bool
    event_id: int | None = None
    counts: dict[str, dict[str, int]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    mismatches: list[str] = field(default_factory=list)
    backup: str | None = None

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _rows(con: sqlite3.Connection, table: str) -> list[dict]:
    try:
        return [dict(r) for r in con.execute(f"SELECT * FROM {table}")]  # noqa: S608 (fixed table names)
    except sqlite3.OperationalError:
        return []


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class _Clock:
    """Legacy local timestamps ('YYYY-MM-DD HH:MM:SS', no zone) -> aware UTC."""

    def __init__(self, tz: str) -> None:
        self.tz = ZoneInfo(tz)

    def __call__(self, value: str | None) -> datetime | None:
        if not value:
            return None
        return datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=self.tz).astimezone(UTC)


def import_legacy(
    db: Session,
    source: Path,
    slug: str,
    name: str,
    *,
    timezone: str = "America/Sao_Paulo",
    status: EventStatus = EventStatus.DRAFT,
    dry_run: bool = False,
    backup_dir: Path | None = None,
    allow_mismatch: bool = False,
) -> Report:
    source = source.resolve()
    if not source.is_file():
        raise ImportAborted(f"arquivo não encontrado: {source}")
    report = Report(source=str(source), source_sha256=_sha(source), dry_run=dry_run)
    if backup_dir is not None and not dry_run:
        backup_dir.mkdir(parents=True, exist_ok=True)
        target = backup_dir / f"legacy-{datetime.now(UTC):%Y%m%dT%H%M%SZ}-{report.source_sha256[:12]}.db"
        shutil.copy2(source, target)
        if _sha(target) != report.source_sha256:
            raise ImportAborted("a cópia de segurança não confere com o original")
        report.backup = str(target)

    con = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        _run(db, con, report, slug, name, timezone, status)
        con.row_factory = None
        _reconcile(db, con, report)
    except Exception:
        db.rollback()
        raise
    finally:
        con.close()
    if report.mismatches and not allow_mismatch:
        db.rollback()
        raise ImportAborted("reconciliação falhou:\n" + "\n".join(report.mismatches[:50]))
    if dry_run:
        db.rollback()
    else:
        db.commit()
    return report


def _run(
    db: Session, con: sqlite3.Connection, report: Report, slug: str, name: str, tz: str, status: EventStatus
) -> None:
    clock = _Clock(tz)
    warn = report.warnings.append
    src = {
        t: _rows(con, t)
        for t in (
            "courses",
            "schools",
            "classes",
            "projects",
            "passports",
            "evaluations",
            "alerts",
            "raffles",
            "settings",
        )
    }
    st = legacy_rules.settings(con)
    event = create_event(
        db,
        None,
        slug,
        name,
        timezone=tz,
        ranking_min_evaluations=int(st["min_avaliacoes"]),
        ranking_min_score=Decimal(str(st["nota_minima"])),
        ranking_min_evaluations_for_score=int(st["min_avaliacoes_nota"]),
    )
    report.event_id = event.id
    warn("PIN do painel antigo NÃO foi importado: crie contas com 'python -m app.cli create-admin'.")

    courses: dict[int, int] = {}
    for r in src["courses"]:
        c = Course(event_id=event.id, name=r["name"])
        db.add(c)
        db.flush()
        courses[r["id"]] = c.id
    schools: dict[int, int] = {}
    for r in src["schools"]:
        s = School(event_id=event.id, name=r["name"])
        db.add(s)
        db.flush()
        schools[r["id"]] = s.id
    classes: dict[int, tuple[int, int]] = {}  # legacy class id -> (new school id, new class id)
    for r in src["classes"]:
        if r["school_id"] not in schools:
            warn(f"turma órfã ignorada (id {r['id']})")
            continue
        k = SchoolClass(school_id=schools[r["school_id"]], name=r["name"])
        db.add(k)
        db.flush()
        classes[r["id"]] = (schools[r["school_id"]], k.id)

    projects: dict[str, Project] = {}
    seen_tokens: set[str] = set()
    for r in src["projects"]:
        code = normalize_code(r["code"])
        if code in projects:
            raise ImportAborted(f"código de projeto duplicado: {code}")
        token = normalize_code(r.get("token") or "") or None
        if token is None or token in seen_tokens:
            token = new_stand_token(db)
            warn(f"projeto {code}: código de estande ausente/duplicado, um novo foi gerado")
        seen_tokens.add(token)
        cid = courses.get(r["course_id"]) if r.get("course_id") else None
        if r.get("course_id") and cid is None:
            warn(f"projeto {code}: curso inexistente, importado sem curso")
        p = Project(
            event_id=event.id,
            code=code,
            title=r["title"][:160],
            team_name=(r.get("team") or "")[:160],
            summary=r.get("summary") or "",
            location=(r.get("location") or "")[:200],
            course_id=cid,
            stand_token=token,
            team_token_hash=sha256(normalize_code(r["team_token"])) if r.get("team_token") else None,
        )
        db.add(p)
        db.flush()
        labels = [str(c).strip()[:160] for c in json.loads(r["criteria"]) if str(c).strip()]
        _new_scheme(db, p, [CriterionIn(lbl) for lbl in labels])
        projects[r["code"]] = p
    if any(len(p.stand_token) < 8 for p in projects.values()):
        warn("códigos de estande antigos (5 caracteres) mantidos: recomenda-se gerar novos e reimprimir os cartazes.")

    passports: dict[str, Passport] = {}
    codes: set[str] = set()
    for r in src["passports"]:
        code = normalize_code(r["code"])
        if code in codes:
            raise ImportAborted(f"passaporte duplicado: {code}")
        codes.add(code)
        sid = schools.get(r["school_id"]) if r.get("school_id") else None
        cid = None
        if r.get("class_id"):
            pair = classes.get(r["class_id"])
            if pair and pair[0] == sid:
                cid = pair[1]
            else:
                warn("passaporte com turma inválida: importado sem turma")
        created = clock(r.get("created")) or datetime.now(UTC)
        activated = clock(r.get("activated"))
        st_ = PassportStatus.ACTIVATED if activated else PassportStatus.DELIVERED if sid else PassportStatus.ISSUED
        p = Passport(
            event_id=event.id,
            code=code,
            status=st_,
            school_id=sid,
            class_id=cid,
            created_at=created,
            delivered_at=(activated or created) if st_ is not PassportStatus.ISSUED else None,
            activated_at=activated,
        )
        db.add(p)
        passports[r["code"]] = p
    db.flush()

    last_completion = datetime.min.replace(tzinfo=UTC)
    imported = 0
    for r in sorted(src["evaluations"], key=lambda x: x["id"]):
        pp, pr = passports.get(r["passport"]), projects.get(r["project"])
        if pp is None or pr is None:
            warn(f"avaliação órfã ignorada (id {r['id']})")
            continue
        sch = db.get(EvaluationScheme, pr.current_scheme_id)
        assert sch is not None
        scores = json.loads(r["scores"])
        if not (
            isinstance(scores, list)
            and len(scores) == len(sch.criteria)
            and all(type(s) is int and 1 <= s <= 5 for s in scores)
        ):
            warn(f"avaliação com notas inválidas ignorada (id {r['id']})")
            continue
        if pp.status is PassportStatus.ISSUED:  # legacy allowed evaluating without activation (D4)
            pp.status, pp.delivered_at, pp.activated_at = PassportStatus.ACTIVATED, pp.created_at, pp.created_at
            warn("passaporte avaliou sem ativação no sistema antigo: importado como ativado")
        ev = _insert(db, event_id=event.id, project=pr, scheme=sch, scores=scores, passport_id=pp.id)
        ev.created_at = clock(r.get("created")) or datetime.now(UTC)
        # Completion order must follow legacy evaluation ids (pioneer badge): strictly increasing times.
        at = max(ev.created_at, last_completion + timedelta(microseconds=1))
        before = pp.challenge_completed_at
        award(db, event, pp, ev.id, at=at)
        if before is None and pp.challenge_completed_at is not None:
            last_completion = at
        imported += 1

    alerts = 0
    for r in src["alerts"]:
        sid = schools.get(r["school_id"])
        if sid is None:
            warn(f"chamada órfã ignorada (id {r['id']})")
            continue
        pair = classes.get(r["class_id"]) if r.get("class_id") else None
        db.add(
            Alert(
                event_id=event.id,
                school_id=sid,
                class_id=pair[1] if pair else None,
                message=r["message"][:300],
                created_at=clock(r["created"]) or datetime.now(UTC),
                ended_at=clock(r.get("ended")),
            )
        )
        alerts += 1
    raffles = 0
    for r in src["raffles"]:
        pp = passports.get(r["passport"])
        if pp is None:
            warn(f"sorteio órfão ignorado (id {r['id']})")
            continue
        db.add(
            RaffleDraw(
                event_id=event.id,
                prize=r["prize"][:120],
                pickup=r["pickup"][:200],
                winner_passport_id=pp.id,
                eligible_count=0,
                eligible_snapshot=[],
                created_at=clock(r["created"]) or datetime.now(UTC),
                claimed_at=clock(r.get("claimed")),
            )
        )
        raffles += 1
    if src["raffles"]:
        warn("sorteios antigos importados sem a lista de elegíveis (o sistema antigo não a registrava).")
    if status is not EventStatus.DRAFT:
        event.status = status
    db.flush()
    audit.record(
        db, None, "event.import_legacy", "event", event.id, event_id=event.id, source_sha256=report.source_sha256
    )

    report.counts = {
        "courses": {"source": len(src["courses"]), "imported": len(courses)},
        "schools": {"source": len(src["schools"]), "imported": len(schools)},
        "classes": {"source": len(src["classes"]), "imported": len(classes)},
        "projects": {"source": len(src["projects"]), "imported": len(projects)},
        "passports": {"source": len(src["passports"]), "imported": len(passports)},
        "evaluations": {"source": len(src["evaluations"]), "imported": imported},
        "alerts": {"source": len(src["alerts"]), "imported": alerts},
        "raffles": {"source": len(src["raffles"]), "imported": raffles},
    }


def _reconcile(db: Session, con: sqlite3.Connection, report: Report) -> None:
    event = db.get(Event, report.event_id)
    assert event is not None
    legacy_rank = legacy_rules.ranking(con)
    v1 = {r.code: r for r in ranking(db, event)}
    for code, lp in legacy_rank.items():
        r = v1.get(normalize_code(code))
        if r is None:
            report.mismatches.append(f"projeto {code} ausente no v1")
            continue
        got = (r.evaluations, r.mean, r.eligible, r.position)
        exp = (lp.n, lp.media, lp.elegivel, lp.pos)
        if got != exp:
            report.mismatches.append(f"ranking {code}: legado {exp} != v1 {got}")
    legacy_badges = legacy_rules.badges(con)
    ids = dict(db.execute(select(Passport.code, Passport.id).where(Passport.event_id == event.id)).all())
    for code, expected in legacy_badges.items():
        pid = ids.get(normalize_code(code))
        if pid is None:
            continue
        got = {d.key for d, a in badges_for(db, event.id, pid) if a is not None}
        if got != expected:
            report.mismatches.append(f"selos {code[:5]}…: legado {sorted(expected)} != v1 {sorted(got)}")
