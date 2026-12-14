import threading

from sqlalchemy import func, select

from app.database.models import BadgeAward, Evaluation
from tests.helpers import (
    create_course,
    create_event,
    create_project,
    deliver,
    evaluate,
    issue,
    member_api,
    open_event,
    ready_visitor,
    visitor,
)


def setup(admin_api, n_projects=3, **event_settings):
    e = create_event(admin_api, **event_settings)
    projects = [create_project(admin_api, e["id"], f"P{i:02d}") for i in range(1, n_projects + 1)]
    open_event(admin_api, e["id"])
    return e, projects


def test_full_flow_points_badges_and_records(admin_api, new_client):
    e, ps = setup(admin_api)
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    stand = v.get(f"/api/v1/visitor/stands/{ps[0]['stand_token'].lower()}").json()
    assert stand["code"] == "P01" and len(stand["scheme"]["criteria"]) == 3 and not stand["already_evaluated"]
    r = evaluate(v, ps[0]["stand_token"], [5, 4, 3])
    assert r.status_code == 201 and r.json()["points"] == 12
    assert [b["key"] for b in r.json()["new_badges"]] == ["primeira"]
    evaluate(v, ps[1]["stand_token"], [3, 3, 3])
    r = evaluate(v, ps[2]["stand_token"], [1, 1, 1])
    body = r.json()
    assert {b["key"] for b in body["new_badges"]} == {"conheca3", "pioneiro", "mostra"}  # only 3 projects
    assert body["passport"]["completed"] and body["passport"]["signatures"] == 3
    assert [x["total"] for x in body["passport"]["records"]] == [12, 9, 3]
    projects = v.get("/api/v1/visitor/projects").json()
    assert all(p["evaluated"] for p in projects) and "stand_token" not in projects[0]


def test_score_validation_rejects_booleans_and_out_of_range(admin_api, new_client):
    e, ps = setup(admin_api, 1)
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    tok = ps[0]["stand_token"]
    for bad in ([True, True, True], [5, 5], [5, 5, 5, 5], [0, 3, 3], [6, 3, 3], [4.5, 3, 3], ["5", 3, 3], None, []):
        assert evaluate(v, tok, bad).status_code == 422, bad
    assert evaluate(v, "ZZZZZZZZ", [3, 3, 3]).status_code == 404
    assert evaluate(v, tok, [3, 3, 3]).status_code == 201


def test_duplicate_and_idempotent_replay(admin_api, new_client, db):
    e, ps = setup(admin_api, 1)
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    tok = ps[0]["stand_token"]
    assert evaluate(v, tok, [4, 4, 4]).status_code == 201
    r = evaluate(v, tok, [4, 4, 4])
    assert r.status_code == 200 and r.json()["replayed"] is True  # network retry: same answer
    r = evaluate(v, tok, [1, 1, 1])
    assert r.status_code == 409 and r.json()["error"]["code"] == "already_evaluated"
    assert db.scalar(select(func.count()).select_from(Evaluation)) == 1


def test_concurrent_submissions_single_evaluation(admin_api, new_client, db):
    e, ps = setup(admin_api, 1)
    p = issue(admin_api, e["id"])[0]
    deliver(admin_api, e["id"], p["id"])
    clients = [visitor(new_client, p["code"]) for _ in range(8)]  # same passport, 8 sessions
    codes, barrier = [], threading.Barrier(8)

    def run(c, scores):
        barrier.wait()
        codes.append(evaluate(c, ps[0]["stand_token"], scores).status_code)

    ts = [threading.Thread(target=run, args=(c, [i % 5 + 1] * 3)) for i, c in enumerate(clients)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert codes.count(201) == 1 and set(codes) <= {201, 200, 409}
    assert db.scalar(select(func.count()).select_from(Evaluation)) == 1
    assert db.scalar(select(func.count()).select_from(BadgeAward)) == 2  # primeira + mostra, once each


def test_concurrent_pioneers_exactly_ten(admin_api, new_client, db):
    e, ps = setup(admin_api, 3)
    vs = [ready_visitor(admin_api, new_client, e["id"])[0] for _ in range(12)]
    for v in vs:
        for p in ps[:2]:
            evaluate(v, p["stand_token"], [3, 3, 3])
    barrier = threading.Barrier(12)

    def run(v):
        barrier.wait()
        assert evaluate(v, ps[2]["stand_token"], [3, 3, 3]).status_code == 201

    ts = [threading.Thread(target=run, args=(v,)) for v in vs]
    [t.start() for t in ts]
    [t.join() for t in ts]
    pioneers = sum(
        any(b["key"] == "pioneiro" and b["earned"] for b in v.get("/api/v1/visitor/me").json()["badges"]) for v in vs
    )
    assert pioneers == 10


def test_unactivated_or_closed_or_draft_refused(admin_api, new_client):
    e = create_event(admin_api)
    p = create_project(admin_api, e["id"], "P01")
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    r = evaluate(v, p["stand_token"], [3, 3, 3])
    assert r.status_code == 409 and r.json()["error"]["code"] == "event_not_open"  # draft
    open_event(admin_api, e["id"])
    assert evaluate(v, p["stand_token"], [3, 3, 3]).status_code == 201
    admin_api.post(f"/api/v1/events/{e['id']}/status", json={"status": "closed"})
    p2 = admin_api.get(f"/api/v1/events/{e['id']}/projects").json()[0]
    assert evaluate(v, p2["stand_token"], [3, 3, 3]).status_code in (200, 409)


def test_alert_pauses_and_resumes(admin_api, new_client):
    e, ps = setup(admin_api, 2)
    eid = e["id"]
    s = admin_api.post(f"/api/v1/events/{eid}/schools", json={"name": "Escola"}).json()
    c1 = admin_api.post(f"/api/v1/events/{eid}/schools/{s['id']}/classes", json={"name": "A"}).json()
    c2 = admin_api.post(f"/api/v1/events/{eid}/schools/{s['id']}/classes", json={"name": "B"}).json()
    va, _ = ready_visitor(admin_api, new_client, eid, s["id"], c1["id"])
    vb, _ = ready_visitor(admin_api, new_client, eid, s["id"], c2["id"])
    vf, _ = ready_visitor(admin_api, new_client, eid)
    alert = admin_api.post(f"/api/v1/events/{eid}/alerts", json={"school_id": s["id"], "class_id": c1["id"]}).json()
    assert alert["message"] == "Visitantes desta escola: retornem ao ônibus."
    r = evaluate(va, ps[0]["stand_token"], [3, 3, 3])
    assert r.status_code == 423 and r.json()["error"]["code"] == "evaluations_paused"
    me = va.get("/api/v1/visitor/me").json()
    assert me["paused"] and me["alerts"][0]["id"] == alert["id"]
    assert evaluate(vb, ps[0]["stand_token"], [3, 3, 3]).status_code == 201
    assert evaluate(vf, ps[0]["stand_token"], [3, 3, 3]).status_code == 201
    admin_api.post(f"/api/v1/events/{eid}/alerts/{alert['id']}/end")
    assert evaluate(va, ps[0]["stand_token"], [3, 3, 3]).status_code == 201
    whole = admin_api.post(f"/api/v1/events/{eid}/alerts", json={"school_id": s["id"]}).json()
    assert evaluate(vb, ps[1]["stand_token"], [3, 3, 3]).status_code == 423
    assert admin_api.get(f"/api/v1/events/{eid}/alerts").json()[0]["id"] == whole["id"]


def test_stand_of_other_event_not_found(admin_api, new_client):
    e1, _ = setup(admin_api, 1)
    e2 = create_event(admin_api, "outro")
    p2 = create_project(admin_api, e2["id"], "P01")
    v, _ = ready_visitor(admin_api, new_client, e1["id"])
    assert v.get(f"/api/v1/visitor/stands/{p2['stand_token']}").status_code == 404
    assert evaluate(v, p2["stand_token"], [3, 3, 3]).status_code == 404


def test_criteria_versioning_after_use(admin_api, new_client):
    e, ps = setup(admin_api, 1)
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    evaluate(v, ps[0]["stand_token"], [5, 5, 5])
    url = f"/api/v1/events/{e['id']}/projects/{ps[0]['id']}"
    r = admin_api.patch(url, json={"criteria": [{"label": "Novo A"}, {"label": "Novo B"}]})
    assert r.json()["scheme"]["version"] == 2
    history = admin_api.get(url + "/schemes").json()
    assert [h["version"] for h in history] == [1, 2] and history[0]["criteria"][0]["label"] == "Clareza da explicação"
    v2, _ = ready_visitor(admin_api, new_client, e["id"])
    assert evaluate(v2, ps[0]["stand_token"], [3, 3, 3]).status_code == 422
    assert evaluate(v2, ps[0]["stand_token"], [3, 3]).status_code == 201
    res = admin_api.get(f"/api/v1/events/{e['id']}/projects/{ps[0]['id']}/results").json()
    assert [s["evaluations"] for s in res["schemes"]] == [1, 1]
    assert res["mean"] == 4.0  # (5 + 3) / 2: each evaluation's own mean


def test_weighted_mean(admin_api, new_client):
    e = create_event(admin_api)
    r = admin_api.post(
        f"/api/v1/events/{e['id']}/projects",
        json={"code": "P01", "title": "t", "criteria": [{"label": "a", "weight": 3}, {"label": "b"}]},
    )
    p = r.json()
    open_event(admin_api, e["id"])
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    evaluate(v, p["stand_token"], [5, 1])
    res = admin_api.get(f"/api/v1/events/{e['id']}/projects/{p['id']}/results").json()
    assert res["mean"] == 4.0 and res["total_points"] == 6


def test_team_results_own_project_only(admin_api, new_client, make_user):
    e, ps = setup(admin_api, 2)
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    evaluate(v, ps[0]["stand_token"], [5, 4, 3])
    evaluate(v, ps[1]["stand_token"], [1, 1, 1])
    tok = admin_api.post(f"/api/v1/events/{e['id']}/projects/{ps[0]['id']}/team-token").json()["team_token"]
    team = new_client()
    r = team.post("/api/v1/team/session", json={"token": tok.lower()})
    assert r.status_code == 200
    res = team.get("/api/v1/team/results").json()
    assert res["code"] == "P01" and res["evaluations"] == 1 and res["mean"] == 4.0
    crit = res["schemes"][0]["criteria"]
    assert [c["mean"] for c in crit] == [5.0, 4.0, 3.0] and crit[0]["distribution"]["5"] == 1
    assert set(res["records"][0]) == {"scores", "total", "created_at"}  # anonymous
    assert team.get(f"/api/v1/events/{e['id']}/ranking").status_code == 403  # not published
    assert team.get(f"/api/v1/events/{e['id']}/projects/{ps[1]['id']}/results").status_code == 401
    # rotation revokes the old team session and invalidates the old link
    admin_api.post(f"/api/v1/events/{e['id']}/projects/{ps[0]['id']}/team-token")
    assert team.get("/api/v1/team/results").status_code == 401
    assert new_client().post("/api/v1/team/session", json={"token": tok}).status_code == 404
    # team member with a user account
    member = member_api(admin_api, new_client, make_user, e["id"], "team", "t@example.org", ps[0]["id"])
    assert member.get(f"/api/v1/events/{e['id']}/projects/{ps[0]['id']}/results").status_code == 200
    assert member.get(f"/api/v1/events/{e['id']}/projects/{ps[1]['id']}/results").status_code == 403
    assert member.get(f"/api/v1/events/{e['id']}/ranking").status_code == 403


def test_ranking_publication(admin_api, new_client):
    e, ps = setup(admin_api, 1, ranking_min_evaluations=1)
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    evaluate(v, ps[0]["stand_token"], [4, 4, 4])
    assert v.get(f"/api/v1/events/{e['id']}/ranking").status_code == 403
    admin_api.post(f"/api/v1/events/{e['id']}/results-publication", json={"published": True})
    rows = v.get(f"/api/v1/events/{e['id']}/ranking").json()["rows"]
    assert rows[0]["position"] == 1 and rows[0]["mean"] == 4.0


def test_jury_separate_from_visitors(admin_api, new_client, make_user):
    e, ps = setup(admin_api, 1, ranking_min_evaluations=1)
    judge = member_api(admin_api, new_client, make_user, e["id"], "judge", "j@example.org")
    url = f"/api/v1/events/{e['id']}/projects/{ps[0]['id']}/jury-evaluations"
    assert judge.post(url, json={"scores": [5, 5, 5]}).status_code == 201
    assert judge.post(url, json={"scores": [5, 5, 5]}).status_code == 200
    assert judge.post(url, json={"scores": [1, 1, 1]}).status_code == 409
    assert judge.post(url, json={"scores": [True, 5, 5]}).status_code == 422
    visitors = admin_api.get(f"/api/v1/events/{e['id']}/ranking").json()["rows"]
    assert visitors[0]["evaluations"] == 0  # jury never mixed into the visitor ranking
    jury = admin_api.get(f"/api/v1/events/{e['id']}/ranking?kind=judge").json()["rows"]
    assert jury[0]["evaluations"] == 1 and jury[0]["mean"] == 5.0
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    assert v.post(url, json={"scores": [5, 5, 5]}).status_code == 401


def test_badges_course_rules(admin_api, new_client):
    e = create_event(admin_api)
    eid = e["id"]
    eng, bio = create_course(admin_api, eid, "Eng"), create_course(admin_api, eid, "Bio")
    p1 = create_project(admin_api, eid, "P01", course_id=eng)
    p2 = create_project(admin_api, eid, "P02", course_id=eng)
    p3 = create_project(admin_api, eid, "P03", course_id=bio)
    p4 = create_project(admin_api, eid, "P04")  # no course
    open_event(admin_api, eid)
    v, _ = ready_visitor(admin_api, new_client, eid)
    keys = []
    for p in (p1, p4, p2, p3):
        keys.append({b["key"] for b in evaluate(v, p["stand_token"], [1, 2, 3]).json()["new_badges"]})
    assert keys == [{"primeira"}, set(), {"conheca3", "pioneiro", "curso"}, {"ponte", "mostra"}]


def test_team_code_guessing_is_rate_limited(new_client):
    t = new_client()
    codes = [t.post("/api/v1/team/session", json={"token": f"EQ-WRONG{i:04d}"}).status_code for i in range(31)]
    assert codes[:30] == [404] * 30 and codes[30] == 429


def test_closing_during_submissions_is_consistent(admin_api, new_client, db):
    """Closing races with submissions: every confirmed evaluation exists, none lands after the close."""
    from app.database.models import AuditEntry

    e, ps = setup(admin_api, 2)
    vs = [ready_visitor(admin_api, new_client, e["id"])[0] for _ in range(12)]
    barrier = threading.Barrier(13)
    codes: list[int] = []

    def submit(v):
        barrier.wait()
        for p in ps:
            codes.append(evaluate(v, p["stand_token"], [4, 4, 4]).status_code)

    def close():
        barrier.wait()
        assert admin_api.post(f"/api/v1/events/{e['id']}/status", json={"status": "closed"}).status_code == 200

    ts = [threading.Thread(target=submit, args=(v,)) for v in vs] + [threading.Thread(target=close)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert set(codes) <= {201, 409}
    assert db.scalar(select(func.count()).select_from(Evaluation)) == codes.count(201)
    closed_at = db.scalar(select(func.max(AuditEntry.created_at)).where(AuditEntry.action == "event.status"))
    last = db.scalar(select(func.max(Evaluation.created_at)))
    if closed_at is not None and last is not None:
        assert last <= closed_at
    assert all(evaluate(v, ps[0]["stand_token"], [4, 4, 4]).status_code in (200, 409) for v in vs)
