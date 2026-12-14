"""Independent transcription of the legacy rules (server.py ``compute_badges``, eligibility in
``/api/admin/projects`` and ``ranking()`` in admin.html), computed straight from a legacy SQLite
file. Used only to reconcile an import: v1 results must equal these.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass

META = 3
DEFAULT_SETTINGS = {"min_avaliacoes": 10, "nota_minima": 4.5, "min_avaliacoes_nota": 4}


@dataclass
class LegacyProject:
    code: str
    n: int
    media: float | None  # round(x, 2), as served by the legacy API
    elegivel: bool
    pos: int | None


def settings(con: sqlite3.Connection) -> dict[str, float]:
    s = dict(DEFAULT_SETTINGS)
    try:
        for k, v in con.execute("SELECT key, value FROM settings"):
            s[k] = v
    except sqlite3.OperationalError:
        pass
    return s


def ranking(con: sqlite3.Connection) -> dict[str, LegacyProject]:
    st = settings(con)
    out: dict[str, LegacyProject] = {}
    for code, crit in con.execute("SELECT code, criteria FROM projects ORDER BY code"):
        nc = len(json.loads(crit))
        totals = [t for (t,) in con.execute("SELECT total FROM evaluations WHERE project=?", (code,))]
        n, soma = len(totals), sum(totals)
        media = soma / (n * nc) if n else None
        por_aval = n >= int(st["min_avaliacoes"])
        por_nota = media is not None and n >= int(st["min_avaliacoes_nota"]) and media >= st["nota_minima"]
        out[code] = LegacyProject(code, n, round(media, 2) if media is not None else None, por_aval or por_nota, None)
    elig = sorted((p for p in out.values() if p.elegivel), key=lambda p: (-(p.media or 0), -p.n))
    pos, last = 0, None
    for i, p in enumerate(elig):
        if p.media != last:
            pos, last = i + 1, p.media
        p.pos = pos
    return out


def badges(con: sqlite3.Connection) -> dict[str, set[str]]:
    proj = con.execute("SELECT code, course_id FROM projects").fetchall()
    course_of = dict(proj)
    by_course: dict[int, set[str]] = {}
    for code, cid in proj:
        if cid is not None:
            by_course.setdefault(cid, set()).add(code)
    regs: dict[str, list[tuple[int, str]]] = {}
    for eid, passport, project in con.execute("SELECT id, passport, project FROM evaluations ORDER BY id"):
        regs.setdefault(passport, []).append((eid, project))
    third = {p: r[META - 1][0] for p, r in regs.items() if len(r) >= META}
    out: dict[str, set[str]] = {}
    for (code,) in con.execute("SELECT code FROM passports"):
        mine = regs.get(code, [])
        n = len(mine)
        done = {p for _, p in mine}
        courses = {course_of.get(c) for c in done} - {None}
        got = {
            "primeira": n >= 1,
            "conheca3": n >= META,
            "explorador": n >= 5,
            "maratonista": n >= 10,
            "ponte": len(courses) >= 2,
            "multi": len(courses) >= 3,
            "curso": any(len(cs) >= 2 and cs <= done for cs in by_course.values()),
            "pioneiro": code in third and sum(1 for t in third.values() if t < third[code]) < 10,
            "mostra": bool(proj) and len(done) >= len(proj),
        }
        out[code] = {k for k, v in got.items() if v}
    return out
