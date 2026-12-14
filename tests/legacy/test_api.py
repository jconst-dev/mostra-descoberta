"""HTTP characterization of server.py.

Tests whose docstring starts with ``LEGACY DEFECT`` pin behaviour that the v1.0
plan requires to be fixed. They document the current state; the v1 backend has
its own tests asserting the corrected behaviour.
"""
import re
import sqlite3

import server as legacy
from conftest import DEFAULT_PIN, build_scenario, legacy_rank

PIN = {"pin": DEFAULT_PIN}


def emit(client, n=1):
    st, data = client.post("/api/passports", {"quantidade": n}, **PIN)
    assert st == 201
    return data["codes"]


def stand_tokens(db_path):
    con = sqlite3.connect(db_path)
    out = dict(con.execute("SELECT code, token FROM projects"))
    con.close()
    return out


# ---------------------------------------------------------------- admin auth
def test_admin_requires_pin(server):
    assert server.get("/api/admin/indicador")[0] == 401
    assert server.get("/api/admin/indicador", pin="0000")[0] == 401
    assert server.get("/api/admin/indicador", **PIN)[0] == 200


def test_default_pin_is_plaintext_2026(server, db_path):
    """LEGACY DEFECT: shared numeric PIN with a public default, stored in plain text."""
    con = sqlite3.connect(db_path)
    assert con.execute("SELECT pin FROM admin").fetchone()[0] == "2026"


def test_change_pin(server):
    assert server.post("/api/admin/pin", {"nova": "12a"}, **PIN)[0] == 400
    assert server.post("/api/admin/pin", {"nova": "123456"}, **PIN)[0] == 200
    assert server.get("/api/admin/indicador", **PIN)[0] == 401
    assert server.get("/api/admin/indicador", pin="123456")[0] == 200


def test_no_rate_limit_on_pin(server):
    """LEGACY DEFECT: unlimited PIN guesses (10^4 space for the default length)."""
    for _ in range(30):
        assert server.get("/api/admin/indicador", pin="9999")[0] == 401
    assert server.get("/api/admin/indicador", **PIN)[0] == 200


# ---------------------------------------------------------------- passports
def test_emission_only_by_admin_and_clamped(server):
    assert server.post("/api/passports", {"quantidade": 2})[0] == 401
    assert server.post("/api/passports", {"quantidade": "x"}, **PIN)[0] == 400
    assert len(emit(server, 0)) == 1  # clamped to >= 1
    st, data = server.post("/api/passports", {"quantidade": 900}, **PIN)
    assert st == 201 and len(data["codes"]) == 500  # clamped to <= 500
    assert all(re.fullmatch(r"MD-[A-HJ-NP-Z2-9]{5}", c) for c in data["codes"])


def test_activation(server):
    code = emit(server)[0]
    assert server.post("/api/passports/MD-NOPE0/ativar")[0] == 404
    st, d1 = server.post(f"/api/passports/{code.lower()}/ativar")  # case-insensitive
    assert st == 200 and d1["ativado"]
    st, d2 = server.post(f"/api/passports/{code}/ativar")
    assert d2["ativado"] == d1["ativado"]  # idempotent: first timestamp kept


def test_passport_lookup_is_public(server):
    """Passport code is the bearer credential: anyone with it reads progress."""
    code = emit(server)[0]
    st, data = server.get(f"/api/passports/{code}")
    assert st == 200 and data["assinaturas"] == 0 and data["meta"] == 3 and len(data["selos"]) == 9


def test_projects_require_passport_in_query_string(server):
    """LEGACY DEFECT: credential travels in the URL (?passport=)."""
    code = emit(server)[0]
    assert server.get("/api/projects")[0] == 403
    st, data = server.get(f"/api/projects?passport={code}")
    assert st == 200 and len(data) == 4
    assert "token" not in data[0] and "team_token" not in data[0]  # secrets hidden from visitors


# ---------------------------------------------------------------- evaluations
def test_evaluation_flow(server, db_path):
    code = emit(server)[0]
    server.post(f"/api/passports/{code}/ativar")
    tok = stand_tokens(db_path)
    st, stand = server.get(f"/api/estande/{tok['P01']}?passport={code}")
    assert st == 200 and stand["code"] == "P01" and len(stand["criteria"]) == 3
    assert server.get(f"/api/estande/ZZZZZ?passport={code}")[0] == 404
    assert server.get(f"/api/estande/{tok['P01']}")[0] == 403

    body = {"passport": code, "estande": tok["P01"], "scores": [5, 4, 3]}
    st, data = server.post("/api/evaluate", body)
    assert st == 201 and data["pontos"] == 12
    assert [b["id"] for b in data["novos_selos"]] == ["primeira"]
    assert data["passaporte"]["assinaturas"] == 1
    st, data = server.post("/api/evaluate", {**body, "scores": [1, 1, 1]})
    assert st == 409 and data["passaporte"]["registros"][0]["total"] == 12  # unchanged

    for p in ("P02", "P03"):
        st, data = server.post("/api/evaluate", {"passport": code, "estande": tok[p], "scores": [3, 3, 3]})
    assert data["passaporte"]["concluido"] is True
    assert {"conheca3", "pioneiro"} <= {b["id"] for b in data["novos_selos"]}


def test_evaluation_validation(server, db_path):
    code = emit(server)[0]
    tok = stand_tokens(db_path)["P01"]
    bad = [None, [5, 5], [5, 5, 5, 5], [0, 3, 3], [6, 3, 3], [4.5, 3, 3], ["5", 3, 3], "555"]
    for scores in bad:
        st, _ = server.post("/api/evaluate", {"passport": code, "estande": tok, "scores": scores})
        assert st == 400, scores
    assert server.post("/api/evaluate", {"passport": "MD-NOPE0", "estande": tok, "scores": [3, 3, 3]})[0] == 404
    assert server.post("/api/evaluate", {"passport": code, "estande": "P01", "scores": [3, 3, 3]})[0] == 404


def test_evaluation_accepts_booleans(server, db_path):
    """LEGACY DEFECT: True passes ``isinstance(s, int) and 1 <= s <= 5`` and is stored as 1."""
    code = emit(server)[0]
    tok = stand_tokens(db_path)["P01"]
    st, data = server.post("/api/evaluate", {"passport": code, "estande": tok, "scores": [True, True, True]})
    assert st == 201 and data["pontos"] == 3


def test_evaluation_without_activation(server, db_path):
    """LEGACY DEFECT: a passport that was never activated (never handed out) can evaluate."""
    code = emit(server)[0]
    tok = stand_tokens(db_path)["P01"]
    assert server.post("/api/evaluate", {"passport": code, "estande": tok, "scores": [3, 3, 3]})[0] == 201


def test_invalid_json_is_treated_as_empty(server):
    st, _ = server.request("POST", "/api/evaluate", raw=b"{not json")
    assert st == 404  # body silently becomes {} -> 'passport not found'


# ---------------------------------------------------------------- projects / criteria
def test_save_project_and_criteria_mutability(server, db_path):
    payload = {"code": "p 99!", "title": "Novo", "criteria": ["A", " ", "B"], "location": "x" * 500}
    st, data = server.post("/api/admin/projects", payload, **PIN)
    assert st == 200 and data["code"] == "P99"
    con = sqlite3.connect(db_path)
    crit, loc, tok, team = con.execute("SELECT criteria, location, token, team_token FROM projects WHERE code='P99'").fetchone()
    assert crit == '["A", "B"]' and len(loc) == 200 and re.fullmatch(r"[A-HJ-NP-Z2-9]{5}", tok) and team.startswith("EQ-")
    code = emit(server)[0]
    assert server.post("/api/evaluate", {"passport": code, "estande": tok, "scores": [4, 4]})[0] == 201
    # count can't change once evaluated...
    assert server.post("/api/admin/projects", {**payload, "criteria": ["A", "B", "C"]}, **PIN)[0] == 409
    # LEGACY DEFECT: ...but criteria *texts* can be rewritten after evaluations exist
    assert server.post("/api/admin/projects", {**payload, "criteria": ["X", "Y"]}, **PIN)[0] == 200
    # upsert keeps the existing stand/team tokens
    assert con.execute("SELECT token FROM projects WHERE code='P99'").fetchone()[0] == tok
    con.close()


def test_rotate_tokens_and_delete_project(server, db_path):
    old = stand_tokens(db_path)["P01"]
    st, data = server.post("/api/admin/projects/P01/novo-codigo", **PIN)
    assert st == 200 and data["token"] != old
    code = emit(server)[0]
    assert server.get(f"/api/estande/{old}?passport={code}")[0] == 404
    st, data = server.post("/api/admin/projects/P01/novo-acesso-equipe", **PIN)
    assert st == 200 and data["team_token"].startswith("EQ-")
    assert server.delete("/api/admin/projects/P01")[0] == 401
    assert server.delete("/api/admin/projects/P01", **PIN)[0] == 200
    assert "P01" not in stand_tokens(db_path)


def test_rotate_team_token_of_missing_project_reports_ok(server):
    """LEGACY DEFECT: rotating a nonexistent project's team token returns 200."""
    assert server.post("/api/admin/projects/NOPE/novo-acesso-equipe", **PIN)[0] == 200


# ---------------------------------------------------------------- team page
def test_team_page_only_own_project_no_ranking(server, db_path):
    con = sqlite3.connect(db_path)
    team = con.execute("SELECT team_token FROM projects WHERE code='P01'").fetchone()[0]
    con.close()
    tok = stand_tokens(db_path)
    code = emit(server)[0]
    server.post("/api/evaluate", {"passport": code, "estande": tok["P01"], "scores": [5, 4, 3]})
    server.post("/api/evaluate", {"passport": code, "estande": tok["P02"], "scores": [1, 1, 1]})
    st, data = server.get(f"/api/equipe/{team.lower()}")
    assert st == 200 and data["code"] == "P01" and data["avaliacoes"] == 1
    assert data["media_geral"] == 4.0 and data["media_criterios"] == [5.0, 4.0, 3.0]
    assert "passport" not in data["registros"][0]  # visitor not identified
    assert "token" not in data and "elegivel" not in data and "pos" not in data
    assert server.get("/api/equipe/EQ-NOPE")[0] == 404


# ---------------------------------------------------------------- schools / alerts
def test_school_alert_pauses_and_resumes(server, db_path):
    st, s = server.post("/api/admin/schools", {"name": "Escola X"}, **PIN)
    sid = s["id"]
    _, c1 = server.post("/api/admin/classes", {"school_id": sid, "name": "A"}, **PIN)
    _, c2 = server.post("/api/admin/classes", {"school_id": sid, "name": "B"}, **PIN)
    assert server.post("/api/admin/classes", {"school_id": sid, "name": "A"}, **PIN)[0] == 409
    a, b, free = emit(server, 3)
    assert server.post(f"/api/admin/passports/{a}/perfil", {"tipo": "escola", "school_id": sid}, **PIN)[0] == 400  # 2 classes
    assert server.post(f"/api/admin/passports/{a}/perfil", {"tipo": "escola", "school_id": sid, "class_id": c1["id"]}, **PIN)[0] == 200
    assert server.post(f"/api/admin/passports/{b}/perfil", {"tipo": "escola", "school_id": sid, "class_id": c2["id"]}, **PIN)[0] == 200
    assert server.post(f"/api/admin/passports/{b}/perfil", {"tipo": "escola", "school_id": sid, "class_id": 999}, **PIN)[0] == 400

    tok = stand_tokens(db_path)["P01"]
    assert server.post("/api/admin/alerts", {"school_id": sid, "class_id": c1["id"]}, **PIN)[0] == 200
    alerts = server.get("/api/admin/alerts", **PIN)[1]
    assert len(alerts) == 1 and alerts[0]["message"] == "Visitantes desta escola: retornem ao ônibus."
    assert server.post("/api/evaluate", {"passport": a, "estande": tok, "scores": [3, 3, 3]})[0] == 423
    assert server.get(f"/api/passports/{a}")[1]["bloqueado"] is True
    assert server.post("/api/evaluate", {"passport": b, "estande": tok, "scores": [3, 3, 3]})[0] == 201
    assert server.post("/api/evaluate", {"passport": free, "estande": tok, "scores": [3, 3, 3]})[0] == 201
    # team page receives all active alerts
    con = sqlite3.connect(db_path)
    team = con.execute("SELECT team_token FROM projects WHERE code='P01'").fetchone()[0]
    con.close()
    assert len(server.get(f"/api/equipe/{team}")[1]["alertas"]) == 1

    server.post(f"/api/admin/alerts/{alerts[0]['id']}/encerrar", **PIN)
    assert server.post("/api/evaluate", {"passport": a, "estande": tok, "scores": [3, 3, 3]})[0] == 201

    # whole-school alert blocks every class
    server.post("/api/admin/alerts", {"school_id": sid, "message": "voltem"}, **PIN)
    assert server.get(f"/api/passports/{b}")[1]["bloqueado"] is True
    # deleting the school detaches passports and removes its alerts
    assert server.delete(f"/api/admin/schools/{sid}", **PIN)[0] == 200
    assert server.get(f"/api/passports/{b}")[1]["bloqueado"] is False
    assert server.get("/api/admin/alerts", **PIN)[1] == []


# ---------------------------------------------------------------- reservations
def test_reservations_are_in_memory(server):
    a = emit(server)[0]
    assert server.post(f"/api/admin/passports/{a}/reservar", **PIN)[1]["expira_em"] == 180
    assert server.post(f"/api/admin/passports/{a}/reservar", **PIN)[0] == 409
    assert server.post(f"/api/admin/passports/{a}/reservar", {"renovar": True}, **PIN)[0] == 200
    assert a in server.get("/api/admin/passports/versao", **PIN)[1]["reservados"]
    legacy.reservas.clear()  # LEGACY DEFECT: a restart loses every reservation
    assert server.post(f"/api/admin/passports/{a}/reservar", **PIN)[0] == 200
    server.post(f"/api/admin/passports/{a}/liberar", **PIN)
    server.post(f"/api/passports/{a}/ativar")
    assert server.post(f"/api/admin/passports/{a}/reservar", **PIN)[0] == 409  # already in use


# ---------------------------------------------------------------- raffles
def test_raffle_eligibility_claim_and_undo(server, db_path):
    assert server.post("/api/admin/sorteios", {"prize": "Kit"}, **PIN)[0] == 409  # nobody eligible
    assert server.post("/api/admin/sorteios", {"prize": " "}, **PIN)[0] == 400
    tok = stand_tokens(db_path)
    a, b = emit(server, 2)
    for p in ("P01", "P02", "P03"):
        server.post("/api/evaluate", {"passport": a, "estande": tok[p], "scores": [3, 3, 3]})
    for p in ("P01", "P02"):
        server.post("/api/evaluate", {"passport": b, "estande": tok[p], "scores": [3, 3, 3]})
    assert server.get("/api/admin/sorteios", **PIN)[1]["elegiveis"] == 1
    st, data = server.post("/api/admin/sorteios", {"prize": "Kit"}, **PIN)
    assert st == 200 and data["ganhador"]["code"] == a and data["concorreram"] == 1
    assert data["ganhador"]["premios"][0]["pickup"] == "Balcão da organização"
    assert server.post("/api/admin/sorteios", {"prize": "Outro"}, **PIN)[0] == 409  # one prize per visitor
    rid = server.get("/api/admin/sorteios", **PIN)[1]["sorteios"][0]["id"]
    server.post(f"/api/admin/sorteios/{rid}/retirado", **PIN)
    assert server.get(f"/api/passports/{a}")[1]["premios"][0]["claimed"]
    server.post(f"/api/admin/sorteios/{rid}/desfazer", **PIN)
    assert server.get(f"/api/passports/{a}")[1]["premios"][0]["claimed"] is None


# ---------------------------------------------------------------- indicators / settings
def test_indicator_and_settings(server):
    st, ind = server.get("/api/admin/indicador", **PIN)
    assert ind["meta_percentual"] == 60 and ind["percentual"] == 0
    bad = {"min_avaliacoes": 0, "nota_minima": 4.5, "min_avaliacoes_nota": 4}
    assert server.post("/api/admin/settings", bad, **PIN)[0] == 400
    assert server.post("/api/admin/settings", {**bad, "min_avaliacoes": 3, "nota_minima": 6}, **PIN)[0] == 400
    st, s = server.post("/api/admin/settings", {**bad, "min_avaliacoes": 3}, **PIN)
    assert st == 200 and s["min_avaliacoes"] == 3


def test_http_ranking_matches_transcription(db_path):
    """GET /api/admin/projects on the 'ranking' scenario feeds the documented ranking."""
    import threading
    from http.server import ThreadingHTTPServer
    from conftest import Client
    con, _ = build_scenario(db_path, "ranking")
    con.close()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), legacy.Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        client = Client(f"http://127.0.0.1:{httpd.server_address[1]}")
        st, projects = client.get("/api/admin/projects", **PIN)
        assert st == 200
        ranked = {p["code"]: p["pos"] for p in legacy_rank(projects)}
        assert ranked == {"P03": 1, "P05": 2, "P08": 2, "P11": 2, "P01": 5, "P06": 6}
        assert all("passport" in r for p in projects for r in p["registros"])  # admin sees passport codes
    finally:
        httpd.shutdown()
        httpd.server_close()
