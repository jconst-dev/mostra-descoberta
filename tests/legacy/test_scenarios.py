"""Characterization of business rules through the nine seed.py scenarios.

These pin the *legacy* behaviour so the v1 port can be checked for equivalence.
"""
import pytest

import seed as legacy_seed
import server as legacy
from conftest import legacy_rank

ALL_SCENARIOS = list(legacy_seed.CENARIOS)


@pytest.mark.parametrize("name", ALL_SCENARIOS)
def test_every_scenario_builds(scenario, name):
    con, _ = scenario(name)
    assert con.execute("SELECT COUNT(*) FROM projects").fetchone()[0] > 0
    assert con.execute("SELECT COUNT(*) FROM passports").fetchone()[0] > 0
    # integrity: one evaluation per passport/project, scores length == criteria length
    for r in con.execute("""SELECT e.scores, e.total, p.criteria FROM evaluations e
                            JOIN projects p ON p.code=e.project"""):
        import json
        sc = json.loads(r["scores"])
        assert len(sc) == len(json.loads(r["criteria"]))
        assert sum(sc) == r["total"]
        assert all(1 <= s <= 5 for s in sc)


EXPECTED_BADGES = {
    "Ativado, sem nenhum selo": set(),
    "Só Primeira descoberta": {"primeira"},
    "2 projetos do mesmo curso (sem Ponte)": {"primeira"},
    "Ponte entre cursos": {"primeira", "ponte"},
    "Conheça três sem Pioneiro (mesmo curso)": {"primeira", "conheca3"},
    "Multidisciplinar (3 cursos)": {"primeira", "conheca3", "ponte", "multi"},
    "Curso completo (Design inteiro)": {"primeira", "conheca3", "curso"},
    "Explorador + Curso completo (Eng.) + projeto sem curso": {"primeira", "conheca3", "explorador", "curso"},
    "Maratonista (10 projetos)": {"primeira", "conheca3", "explorador", "maratonista", "ponte", "multi", "curso"},
    "Mostra completa (todos)": {"primeira", "conheca3", "explorador", "maratonista", "ponte", "multi", "curso", "mostra"},
}
PIONEER = {"primeira", "conheca3", "ponte", "multi", "pioneiro"}


def test_nine_badges_catalogue():
    assert [b["id"] for b in legacy.BADGES] == [
        "primeira", "conheca3", "explorador", "maratonista", "ponte", "multi", "curso", "pioneiro", "mostra"]
    assert legacy.META == 3
    assert [b for b in legacy.BADGES if b.get("principal")][0]["id"] == "conheca3"


def test_selos_scenario_badges(scenario):
    con, s = scenario("selos")
    assert len(s.rotulos) == 20
    for code, label in s.rotulos.items():
        got = {b["id"] for b in legacy.passport_data(con, code)["selos"] if b["conquistado"]}
        expected = PIONEER if label.startswith("Pioneiro") else EXPECTED_BADGES[label]
        assert got == expected, label


def test_badges_ignore_scores(con):
    """Same visits with opposite scores give identical badges."""
    import json
    for code in ("MD-AAAAA", "MD-BBBBB"):
        con.execute("INSERT INTO passports(code, activated) VALUES(?, datetime('now'))", (code,))
    for i, proj in enumerate(("P01", "P02", "P03")):
        con.execute("INSERT INTO evaluations(passport, project, scores, total) VALUES(?,?,?,?)",
                    ("MD-AAAAA", proj, json.dumps([1, 1, 1]), 3))
        con.execute("INSERT INTO evaluations(passport, project, scores, total) VALUES(?,?,?,?)",
                    ("MD-BBBBB", proj, json.dumps([5, 5, 5]), 15))
    con.commit()
    a = [b["conquistado"] for b in legacy.passport_data(con, "MD-AAAAA")["selos"]]
    b = [b["conquistado"] for b in legacy.passport_data(con, "MD-BBBBB")["selos"]]
    assert a == b


def test_pioneer_is_first_ten_by_third_evaluation_id(con):
    import json
    codes = [f"MD-P{i:04d}" for i in range(12)]
    for c in codes:
        con.execute("INSERT INTO passports(code, activated) VALUES(?, datetime('now'))", (c,))
    # passports complete in reverse order of creation: completion is by id of 3rd evaluation
    for c in reversed(codes):
        for proj in ("P01", "P02", "P03"):
            con.execute("INSERT INTO evaluations(passport, project, scores, total) VALUES(?,?,?,?)",
                        (c, proj, json.dumps([3, 3, 3]), 9))
    con.commit()
    pioneers = {c for c in codes if legacy.passport_data(con, c)["selos"][7]["conquistado"]}
    assert pioneers == set(codes[2:])  # codes[11]..codes[2] were the first ten to complete


def admin_projects(con):
    """Same computation as GET /api/admin/projects, done through the HTTP handler code path."""
    st = legacy.get_settings(con)
    import json
    out = []
    for r in con.execute(legacy.PROJECTS_SQL + " ORDER BY p.code").fetchall():
        pr = legacy.project_row(r, admin=True)
        evs = con.execute("SELECT total FROM evaluations WHERE project=?", (pr["code"],)).fetchall()
        n, soma, nc = len(evs), sum(e["total"] for e in evs), len(pr["criteria"])
        media = soma / (n * nc) if n else None
        pr.update(avaliacoes=n, soma=soma, media_geral=round(media, 2) if n else None,
                  por_avaliacoes=n >= st["min_avaliacoes"],
                  por_nota=bool(n) and n >= st["min_avaliacoes_nota"] and media >= st["nota_minima"])
        pr["elegivel"] = pr["por_avaliacoes"] or pr["por_nota"]
        out.append(pr)
    return out


def test_ranking_scenario_boundaries(scenario):
    con, _ = scenario("ranking")
    st = legacy.get_settings(con)
    assert st == {"min_avaliacoes": 10, "nota_minima": 4.5, "min_avaliacoes_nota": 4}
    by = {p["code"]: p for p in admin_projects(con)}
    assert (by["P01"]["avaliacoes"], by["P01"]["por_avaliacoes"], by["P01"]["elegivel"]) == (10, True, True)  # N exact
    assert (by["P02"]["avaliacoes"], by["P02"]["elegivel"]) == (9, False)  # N-1
    assert (by["P03"]["avaliacoes"], by["P03"]["media_geral"], by["P03"]["por_nota"]) == (4, 4.5, True)  # X exact
    assert (by["P04"]["media_geral"], by["P04"]["elegivel"]) == (4.44, False)  # below X
    assert (by["P09"]["media_geral"], by["P09"]["elegivel"]) == (5.0, False)  # 1 eval, needs min for note rule
    assert (by["P15"]["avaliacoes"], by["P15"]["elegivel"]) == (3, False)
    assert by["P14"]["avaliacoes"] == 0 and by["P14"]["media_geral"] is None and not by["P14"]["elegivel"]
    ranked = {p["code"]: p["pos"] for p in legacy_rank(list(by.values()))}
    assert ranked["P03"] == 1
    assert ranked["P05"] == ranked["P08"] == ranked["P11"] == 2  # triple tie shares position
    assert ranked["P01"] == 5  # competition ranking skips positions after a tie
    assert ranked["P06"] == 6
    assert set(ranked) == {"P01", "P03", "P05", "P06", "P08", "P11"}


def test_sem_ranking_scenario_has_no_eligible(scenario):
    con, _ = scenario("sem-ranking")
    assert not [p for p in admin_projects(con) if p["elegivel"]]
    assert legacy_rank(admin_projects(con)) == []


def test_onibus_scenario_blocking(scenario):
    con, s = scenario("onibus")
    for code, label in s.rotulos.items():
        assert legacy.passport_data(con, code)["bloqueado"] == label.startswith("BLOQUEADO"), label
    assert len(legacy.active_alerts(con)) == 2


def test_antes_da_mostra_is_empty(scenario):
    con, _ = scenario("antes-da-mostra")
    assert con.execute("SELECT COUNT(*) FROM passports").fetchone()[0] == 50
    assert con.execute("SELECT COUNT(activated) FROM passports").fetchone()[0] == 0
    assert con.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0] == 0


def test_inicio_nobody_completed(scenario):
    con, _ = scenario("inicio")
    assert legacy.raffle_pool(con) == []
    assert not [p for p in admin_projects(con) if p["elegivel"]]


def test_lotado_volume(scenario):
    con, _ = scenario("lotado")
    assert con.execute("SELECT COUNT(*) FROM projects").fetchone()[0] == 30
    assert con.execute("SELECT COUNT(*) FROM passports").fetchone()[0] == 600
    assert con.execute("SELECT COUNT(activated) FROM passports").fetchone()[0] == 450
    assert 1500 <= con.execute("SELECT COUNT(*) FROM evaluations").fetchone()[0] <= 1700


def test_fim_da_mostra_goal_and_raffles(scenario):
    con, _ = scenario("fim-da-mostra")
    total = con.execute("SELECT COUNT(*) FROM passports").fetchone()[0]
    done = con.execute("""SELECT COUNT(*) FROM (SELECT passport FROM evaluations GROUP BY passport
                          HAVING COUNT(*) >= 3)""").fetchone()[0]
    assert (total, done) == (40, 30)
    rows = con.execute("SELECT passport, claimed FROM raffles").fetchall()
    assert len(rows) == 4 and sum(r["claimed"] is not None for r in rows) == 3
    assert len({r["passport"] for r in rows}) == 4  # one prize per visitor


def test_completo_scenario(scenario):
    con, _ = scenario("completo")
    by = {p["code"]: p for p in admin_projects(con)}
    assert by["P11"]["por_nota"] and not by["P11"]["por_avaliacoes"]
    assert by["P12"]["media_geral"] == 4.5 and by["P12"]["por_nota"]
    for code in ("P10", "P03", "P15"):
        assert not by[code]["elegivel"], code
    assert len(legacy.active_alerts(con)) == 1
    assert con.execute("SELECT COUNT(*) FROM raffles").fetchone()[0] == 2
