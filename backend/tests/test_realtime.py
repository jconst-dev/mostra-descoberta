from tests.helpers import create_event, create_project, evaluate, open_event, ready_visitor


def read_stream(api, eid, after=0):
    r = api.get(f"/api/v1/events/{eid}/stream?after={after}&max_seconds=1")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in r.text.split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line and not line.startswith(":"))
        if "event" in lines:
            events.append((lines.get("id"), lines["event"]))
    return events


def test_sse_routing_and_resume(admin_api, new_client):
    e = create_event(admin_api)
    eid = e["id"]
    p1, p2 = create_project(admin_api, eid, "P01"), create_project(admin_api, eid, "P02")
    open_event(admin_api, eid)
    s1 = admin_api.post(f"/api/v1/events/{eid}/schools", json={"name": "A"}).json()
    s2 = admin_api.post(f"/api/v1/events/{eid}/schools", json={"name": "B"}).json()
    v1, _ = ready_visitor(admin_api, new_client, eid, s1["id"])
    v2, _ = ready_visitor(admin_api, new_client, eid, s2["id"])
    evaluate(v2, p1["stand_token"], [3, 3, 3])
    evaluate(v2, p2["stand_token"], [3, 3, 3])
    admin_api.post(f"/api/v1/events/{eid}/alerts", json={"school_id": s1["id"]})
    tok = admin_api.post(f"/api/v1/events/{eid}/projects/{p1['id']}/team-token").json()["team_token"]
    team = new_client()
    team.post("/api/v1/team/session", json={"token": tok})

    staff = [ev for _, ev in read_stream(admin_api, eid) if ev != "ready"]
    assert staff.count("evaluation.created") == 2 and "alert.created" in staff
    visitor1 = [ev for _, ev in read_stream(v1, eid) if ev != "ready"]
    assert visitor1 == ["alert.created"]
    visitor2 = [ev for _, ev in read_stream(v2, eid) if ev != "ready"]
    assert visitor2 == []  # other school's alert and staff items are not delivered
    team_events = [ev for _, ev in read_stream(team, eid) if ev != "ready"]
    # own project evaluations only (P02 excluded) + bus calls, like the legacy team page
    assert sorted(team_events) == ["alert.created", "evaluation.created"]

    ids = [int(i) for i, ev in read_stream(admin_api, eid) if ev != "ready"]
    resumed = [int(i) for i, ev in read_stream(admin_api, eid, after=ids[0]) if ev != "ready"]
    assert resumed == ids[1:]


def test_sse_requires_session_and_event_access(admin_api, new_client):
    e1, e2 = create_event(admin_api, "a1"), create_event(admin_api, "b1")
    assert new_client().get(f"/api/v1/events/{e1['id']}/stream?max_seconds=1").status_code == 401
    open_event(admin_api, e1["id"])
    v, _ = ready_visitor(admin_api, new_client, e1["id"])
    assert v.get(f"/api/v1/events/{e2['id']}/stream?max_seconds=1").status_code == 404
