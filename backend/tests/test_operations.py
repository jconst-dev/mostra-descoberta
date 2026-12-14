import threading

from sqlalchemy import select

from app.database.models import AuditEntry
from tests.helpers import create_event, create_project, evaluate, member_api, open_event, ready_visitor


def completed_visitors(admin_api, new_client, n=2, goal_reached=(True, True)):
    e = create_event(admin_api)
    ps = [create_project(admin_api, e["id"], f"P{i}") for i in range(1, 4)]
    open_event(admin_api, e["id"])
    vs = []
    for reached in goal_reached[:n]:
        v, p = ready_visitor(admin_api, new_client, e["id"])
        for proj in ps[: 3 if reached else 2]:
            evaluate(v, proj["stand_token"], [3, 3, 3])
        vs.append((v, p))
    return e, vs


def test_raffle_eligibility_snapshot_and_one_prize(admin_api, new_client, db):
    e, vs = completed_visitors(admin_api, new_client, 2, (True, False))
    url = f"/api/v1/events/{e['id']}/raffles"
    assert admin_api.get(url).json()["eligible"] == 1
    r = admin_api.post(url, json={"prize": "Kit", "pickup": ""})
    d = r.json()
    assert r.status_code == 201 and d["winner_passport_id"] == vs[0][1]["id"] and d["eligible_count"] == 1
    assert d["pickup"] == "Balcão da organização"
    assert admin_api.post(url, json={"prize": "Outro"}).status_code == 409  # one prize per visitor
    prizes = vs[0][0].get("/api/v1/visitor/me").json()["prizes"]
    assert prizes[0]["prize"] == "Kit" and prizes[0]["claimed_at"] is None
    actions = db.scalars(select(AuditEntry.action).where(AuditEntry.action.like("raffle.%"))).all()
    assert actions == ["raffle.draw"]


def test_raffle_claim_undo_and_concurrent_claim(admin_api, new_client):
    e, _ = completed_visitors(admin_api, new_client, 1, (True,))
    url = f"/api/v1/events/{e['id']}/raffles"
    d = admin_api.post(url, json={"prize": "Kit"}).json()
    codes, barrier = [], threading.Barrier(4)

    def run():
        barrier.wait()
        codes.append(admin_api.post(f"{url}/{d['id']}/claim").status_code)

    ts = [threading.Thread(target=run) for _ in range(4)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 409, 409, 409]
    assert admin_api.delete(f"{url}/{d['id']}/claim").json()["claimed_at"] is None
    assert admin_api.delete(f"{url}/{d['id']}/claim").status_code == 409


def test_concurrent_draws_distinct_winners(admin_api, new_client):
    e, _ = completed_visitors(admin_api, new_client, 2, (True, True))
    url = f"/api/v1/events/{e['id']}/raffles"
    res, barrier = [], threading.Barrier(3)

    def run(i):
        barrier.wait()
        r = admin_api.post(url, json={"prize": f"Prêmio {i}"})
        res.append((r.status_code, r.json().get("winner_passport_id")))

    ts = [threading.Thread(target=run, args=(i,)) for i in range(3)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    winners = [w for st, w in res if st == 201]
    assert len(winners) == 2 and len(set(winners)) == 2 and sorted(st for st, _ in res) == [201, 201, 409]


def test_raffles_organizer_only(admin_api, new_client, make_user):
    e, _ = completed_visitors(admin_api, new_client, 1, (True,))
    att = member_api(admin_api, new_client, make_user, e["id"], "attendant", "att@example.org")
    assert att.post(f"/api/v1/events/{e['id']}/raffles", json={"prize": "x"}).status_code == 403


def test_notifications_routing_and_reads(admin_api, new_client, make_user):
    e = create_event(admin_api)
    eid = e["id"]
    s = admin_api.post(f"/api/v1/events/{eid}/schools", json={"name": "Escola"}).json()
    v_school, _ = ready_visitor(admin_api, new_client, eid, s["id"])
    v_free, _ = ready_visitor(admin_api, new_client, eid)
    att = member_api(admin_api, new_client, make_user, eid, "attendant", "att@example.org")
    url = f"/api/v1/events/{eid}/notifications"
    for aud, extra in (("all", {}), ("visitors", {}), ("staff", {}), ("teams", {}), ("school", {"school_id": s["id"]})):
        assert admin_api.post(url, json={"audience": aud, "title": f"aviso {aud}", **extra}).status_code == 201
    titles = lambda api: sorted(n["title"] for n in api.get(url + "/inbox").json())  # noqa: E731
    assert titles(v_school) == ["aviso all", "aviso school", "aviso visitors"]
    assert titles(v_free) == ["aviso all", "aviso visitors"]
    assert titles(att) == ["aviso all", "aviso staff"]
    nid = v_free.get(url + "/inbox").json()[0]["id"]
    assert v_free.post(f"{url}/{nid}/read").status_code == 204
    assert v_free.post(f"{url}/{nid}/read").status_code == 204  # idempotent
    assert any(n["read"] for n in v_free.get(url + "/inbox").json())
    staff_only = next(n for n in admin_api.get(url).json() if n["audience"] == "staff")
    assert v_free.post(f"{url}/{staff_only['id']}/read").status_code == 404


def test_notification_rejects_credentials_and_bus_call_notifies(admin_api, new_client):
    e = create_event(admin_api)
    eid = e["id"]
    url = f"/api/v1/events/{eid}/notifications"
    r = admin_api.post(url, json={"audience": "all", "title": "x", "body": "use o passaporte MD-ABCDEFGH"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "credential_in_message"
    s = admin_api.post(f"/api/v1/events/{eid}/schools", json={"name": "Escola"}).json()
    v, _ = ready_visitor(admin_api, new_client, eid, s["id"])
    a = admin_api.post(f"/api/v1/events/{eid}/alerts", json={"school_id": s["id"], "message": "Voltem"}).json()
    assert [n["body"] for n in v.get(url + "/inbox").json()] == ["Voltem"]
    admin_api.post(f"/api/v1/events/{eid}/alerts/{a['id']}/end")
    assert v.get(url + "/inbox").json() == []  # expired with the alert


def test_school_crud_and_delete_detaches(admin_api, new_client):
    e = create_event(admin_api)
    eid = e["id"]
    s = admin_api.post(f"/api/v1/events/{eid}/schools", json={"name": "Escola"}).json()
    assert admin_api.post(f"/api/v1/events/{eid}/schools", json={"name": "Escola"}).status_code == 409
    c = admin_api.post(f"/api/v1/events/{eid}/schools/{s['id']}/classes", json={"name": "A"}).json()
    assert admin_api.post(f"/api/v1/events/{eid}/schools/{s['id']}/classes", json={"name": "A"}).status_code == 409
    v, _ = ready_visitor(admin_api, new_client, eid, s["id"], c["id"])
    admin_api.post(f"/api/v1/events/{eid}/alerts", json={"school_id": s["id"]})
    overview = admin_api.get(f"/api/v1/events/{eid}/schools").json()
    assert overview[0]["passports"] == 1 and overview[0]["classes"][0]["passports"] == 1 and overview[0]["alerts"]
    assert admin_api.delete(f"/api/v1/events/{eid}/schools/{s['id']}").status_code == 204
    me = v.get("/api/v1/visitor/me").json()
    assert me["school"] is None and me["paused"] is False
    assert admin_api.get(f"/api/v1/events/{eid}/alerts").json() == []
