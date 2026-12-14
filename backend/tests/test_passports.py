import re
import threading

from sqlalchemy import update

from app.database.models import PassportReservation
from tests.helpers import create_event, deliver, issue, member_api, open_event, visitor


def _school(api, eid, name, classes=()):
    r = api.post(f"/api/v1/events/{eid}/schools", json={"name": name})
    assert r.status_code == 201, r.text
    s = r.json()
    ids = []
    for c in classes:
        rc = api.post(f"/api/v1/events/{eid}/schools/{s['id']}/classes", json={"name": c})
        assert rc.status_code == 201, rc.text
        ids.append(rc.json()["id"])
    return s["id"], ids


def test_issue_batch_and_format(admin_api):
    e = create_event(admin_api)
    out = issue(admin_api, e["id"], 5)
    assert len(out) == 5 and len({p["code"] for p in out}) == 5
    assert all(re.fullmatch(r"MD-[A-HJ-NP-Z2-9]{8}", p["code"]) and p["status"] == "issued" for p in out)
    url = f"/api/v1/events/{e['id']}/passports"
    assert admin_api.post(url, json={"quantity": 0}).status_code == 422
    assert admin_api.post(url, json={"quantity": 501}).status_code == 422
    page = admin_api.get(url + "?limit=2").json()
    assert page["total"] == 5 and len(page["items"]) == 2


def test_attendant_cannot_issue_or_revoke(admin_api, make_user, new_client):
    e = create_event(admin_api)
    att = member_api(admin_api, new_client, make_user, e["id"], "attendant", "att@example.org")
    assert att.post(f"/api/v1/events/{e['id']}/passports", json={"quantity": 1}).status_code == 403
    p = issue(admin_api, e["id"])[0]
    assert att.post(f"/api/v1/events/{e['id']}/passports/{p['id']}/revocation", json={}).status_code == 403
    assert att.post(f"/api/v1/events/{e['id']}/passports/next").status_code == 200


def test_reservation_conflict_renewal_and_expiry(admin_api, make_user, new_client, db):
    e = create_event(admin_api)
    att = member_api(admin_api, new_client, make_user, e["id"], "attendant", "att@example.org")
    p = issue(admin_api, e["id"])[0]
    url = f"/api/v1/events/{e['id']}/passports/{p['id']}/reservation"
    r = admin_api.post(url)
    assert r.status_code == 200 and r.json()["reserved_by_me"]
    assert att.post(url).status_code == 409
    assert admin_api.post(url).status_code == 200  # renewal by the holder
    # delivery by another attendant is refused while reserved
    assert att.post(f"/api/v1/events/{e['id']}/passports/{p['id']}/delivery", json={}).status_code == 409
    # survives "restart": state is in the database; expiry frees it
    db.execute(update(PassportReservation).values(expires_at=PassportReservation.created_at))
    db.commit()
    assert att.post(url).status_code == 200


def test_reserve_next_concurrent_never_duplicates(admin_api, make_user, new_client):
    e = create_event(admin_api)
    issue(admin_api, e["id"], 6)
    clients = [
        member_api(admin_api, new_client, make_user, e["id"], "attendant", f"a{i}@example.org") for i in range(6)
    ]
    got, barrier = [], threading.Barrier(6)

    def run(c):
        barrier.wait()
        r = c.post(f"/api/v1/events/{e['id']}/passports/next")
        got.append((r.status_code, r.json().get("id")))

    ts = [threading.Thread(target=run, args=(c,)) for c in clients]
    [t.start() for t in ts]
    [t.join() for t in ts]
    ids = [i for st, i in got if st == 200]
    assert len(ids) == len(set(ids)) == 6


def test_concurrent_reserve_same_passport_one_wins(admin_api, make_user, new_client):
    e = create_event(admin_api)
    p = issue(admin_api, e["id"])[0]
    clients = [
        member_api(admin_api, new_client, make_user, e["id"], "attendant", f"b{i}@example.org") for i in range(5)
    ]
    codes, barrier = [], threading.Barrier(5)

    def run(c):
        barrier.wait()
        codes.append(c.post(f"/api/v1/events/{e['id']}/passports/{p['id']}/reservation").status_code)

    ts = [threading.Thread(target=run, args=(c,)) for c in clients]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(codes) == [200, 409, 409, 409, 409]


def test_delivery_profile_rules(admin_api):
    e = create_event(admin_api)
    eid = e["id"]
    multi, (c1, c2) = _school(admin_api, eid, "Escola Alfa", ["9A", "9B"])
    single, (only,) = _school(admin_api, eid, "Colégio Beta", ["Única"])
    none, _ = _school(admin_api, eid, "Escola Gama")
    p1, p2, p3, p4 = issue(admin_api, eid, 4)
    url = f"/api/v1/events/{eid}/passports/{{}}/delivery"
    assert admin_api.post(url.format(p1["id"]), json={"school_id": multi}).json()["error"]["code"] == "class_required"
    assert admin_api.post(url.format(p1["id"]), json={"school_id": multi, "class_id": only}).status_code == 400
    assert deliver(admin_api, eid, p1["id"], multi, c2)["class_id"] == c2
    assert deliver(admin_api, eid, p2["id"], single)["class_id"] == only  # auto-assigned
    assert deliver(admin_api, eid, p3["id"], none)["class_id"] is None
    free = deliver(admin_api, eid, p4["id"])
    assert free["school_id"] is None and free["status"] == "delivered"
    assert admin_api.post(url.format(p4["id"]), json={}).status_code == 409  # already delivered
    r = admin_api.put(f"/api/v1/events/{eid}/passports/{p4['id']}/profile", json={"school_id": multi, "class_id": c1})
    assert r.status_code == 200 and r.json()["class_id"] == c1


def test_activation_states(admin_api, new_client):
    e = create_event(admin_api)
    p = issue(admin_api, e["id"])[0]
    v = new_client()
    r = v.post("/api/v1/visitor/session", json={"code": p["code"]})
    assert r.status_code == 409 and r.json()["error"]["code"] == "passport_not_delivered"
    assert v.post("/api/v1/visitor/session", json={"code": "MD-NOPE0000"}).status_code == 404
    deliver(admin_api, e["id"], p["id"])
    v = visitor(new_client, p["code"].lower())  # case-insensitive
    me = v.get("/api/v1/visitor/me").json()
    assert me["status"] == "activated" and me["signatures"] == 0 and me["goal"] == 3 and len(me["badges"]) == 9
    first = me["activated_at"]
    v2 = visitor(new_client, p["code"])  # idempotent re-activation, new session
    assert v2.get("/api/v1/visitor/me").json()["activated_at"] == first


def test_revocation_kills_sessions(admin_api, new_client):
    e = create_event(admin_api)
    p = issue(admin_api, e["id"])[0]
    deliver(admin_api, e["id"], p["id"])
    v = visitor(new_client, p["code"])
    r = admin_api.post(f"/api/v1/events/{e['id']}/passports/{p['id']}/revocation", json={"reason": "perdido"})
    assert r.json()["status"] == "revoked"
    assert v.get("/api/v1/visitor/me").status_code == 401
    assert new_client().post("/api/v1/visitor/session", json={"code": p["code"]}).status_code == 403


def test_activation_rate_limited(admin_api, new_client):
    v = new_client()
    codes = [v.post("/api/v1/visitor/session", json={"code": f"MD-XXXX{i:04d}"}).status_code for i in range(31)]
    assert codes[:30] == [404] * 30 and codes[30] == 429


def test_valid_activations_from_one_network_are_not_limited(admin_api, new_client):
    """A school group behind one IP (or every visitor behind the proxy) must not be locked out."""
    e = create_event(admin_api)
    open_event(admin_api, e["id"])
    cards = issue(admin_api, e["id"], 40)
    for c in cards:
        deliver(admin_api, e["id"], c["id"])
    v = new_client()
    assert v.post("/api/v1/visitor/session", json={"code": "MD-XXXX0000"}).status_code == 404
    assert all(v.post("/api/v1/visitor/session", json={"code": c["code"]}).status_code == 200 for c in cards)


def test_lookup_by_code_and_isolation(admin_api, make_user, new_client):
    a, b = create_event(admin_api, "ev-a"), create_event(admin_api, "ev-b")
    pb = issue(admin_api, b["id"])[0]
    att = member_api(admin_api, new_client, make_user, a["id"], "attendant", "att@example.org")
    assert att.get(f"/api/v1/events/{a['id']}/passports/by-code/{pb['code']}").status_code == 404
    assert att.get(f"/api/v1/events/{b['id']}/passports").status_code == 404
    assert att.post(f"/api/v1/events/{a['id']}/passports/{pb['id']}/reservation").status_code == 404
    assert admin_api.get(f"/api/v1/events/{b['id']}/passports/by-code/{pb['code']}").json()["id"] == pb["id"]


def test_visitor_cannot_reach_staff_routes(admin_api, new_client):
    e = create_event(admin_api)
    open_event(admin_api, e["id"])
    p = issue(admin_api, e["id"])[0]
    deliver(admin_api, e["id"], p["id"])
    v = visitor(new_client, p["code"])
    assert v.get(f"/api/v1/events/{e['id']}/passports").status_code == 401
    assert v.get("/api/v1/events").status_code == 401
