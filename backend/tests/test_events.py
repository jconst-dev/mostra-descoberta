from sqlalchemy import select

from app.database.models import BadgeDefinition, Passport
from tests.helpers import create_course, create_event, create_project, member_api, open_event


def test_create_event_seeds_nine_badges(admin_api, db):
    e = create_event(admin_api)
    assert e["status"] == "draft" and e["challenge_goal"] == 3 and e["ranking_min_score"] == "4.50"
    keys = db.scalars(
        select(BadgeDefinition.key).where(BadgeDefinition.event_id == e["id"]).order_by(BadgeDefinition.position)
    ).all()
    assert keys == [
        "primeira",
        "conheca3",
        "explorador",
        "maratonista",
        "ponte",
        "multi",
        "curso",
        "pioneiro",
        "mostra",
    ]


def test_event_validation(admin_api):
    assert admin_api.post("/api/v1/events", json={"slug": "Bad Slug", "name": "x"}).status_code == 400
    assert (
        admin_api.post("/api/v1/events", json={"slug": "ok", "name": "x", "timezone": "Mars/Base"}).status_code == 400
    )
    assert admin_api.post("/api/v1/events", json={"slug": "ok", "name": "x", "ranking_min_score": 6}).status_code == 422
    create_event(admin_api, "ok")
    assert admin_api.post("/api/v1/events", json={"slug": "ok", "name": "x"}).status_code == 409


def test_status_transitions(admin_api):
    e = create_event(admin_api)
    url = f"/api/v1/events/{e['id']}/status"
    assert admin_api.post(url, json={"status": "closed"}).status_code == 409
    for st in ("open", "closed", "archived"):
        assert admin_api.post(url, json={"status": st}).json()["status"] == st
    assert admin_api.post(url, json={"status": "open"}).status_code == 409  # no reopening


def test_closed_event_freezes_results_rules(admin_api):
    e = create_event(admin_api)
    open_event(admin_api, e["id"])
    admin_api.post(f"/api/v1/events/{e['id']}/status", json={"status": "closed"})
    url = f"/api/v1/events/{e['id']}"
    assert admin_api.patch(url, json={"ranking_min_evaluations": 3}).status_code == 409
    assert admin_api.patch(url, json={"name": "Novo nome"}).status_code == 200
    assert admin_api.post(f"/api/v1/events/{e['id']}/courses", json={"name": "X"}).status_code == 409


def test_challenge_goal_updates_main_badge(admin_api, db):
    e = create_event(admin_api)
    admin_api.patch(f"/api/v1/events/{e['id']}", json={"challenge_goal": 4})
    main = db.scalar(select(BadgeDefinition).where(BadgeDefinition.event_id == e["id"], BadgeDefinition.is_main))
    assert main.threshold == 4 and main.rule_version == 2


def test_cross_event_isolation(admin_api, make_user, new_client):
    a = create_event(admin_api, "evento-a")
    b = create_event(admin_api, "evento-b")
    org_a = member_api(admin_api, new_client, make_user, a["id"], "organizer", "orga@example.org")
    assert [e["slug"] for e in org_a.get("/api/v1/events").json()] == ["evento-a"]
    assert org_a.get(f"/api/v1/events/{b['id']}").status_code == 404
    assert org_a.patch(f"/api/v1/events/{b['id']}", json={"name": "x"}).status_code == 404
    assert org_a.post(f"/api/v1/events/{b['id']}/courses", json={"name": "x"}).status_code == 404
    assert org_a.get(f"/api/v1/events/{b['id']}/projects").status_code == 404
    # a course of event B cannot be attached to a project of event A
    cb = create_course(admin_api, b["id"], "Biologia")
    r = org_a.post(
        f"/api/v1/events/{a['id']}/projects",
        json={"code": "P01", "title": "t", "criteria": [{"label": "c"}], "course_id": cb},
    )
    assert r.status_code == 404
    pa = create_project(org_a, a["id"], "P01")
    assert org_a.get(f"/api/v1/events/{b['id']}/projects/{pa['id']}").status_code == 404
    assert admin_api.get(f"/api/v1/events/{b['id']}/projects/{pa['id']}").status_code == 404


def test_role_restrictions(admin_api, make_user, new_client):
    e = create_event(admin_api)
    att = member_api(admin_api, new_client, make_user, e["id"], "attendant", "att@example.org")
    assert att.get(f"/api/v1/events/{e['id']}").status_code == 200
    assert att.patch(f"/api/v1/events/{e['id']}", json={"name": "x"}).status_code == 403
    assert att.post(f"/api/v1/events/{e['id']}/courses", json={"name": "x"}).status_code == 403
    assert att.post("/api/v1/events", json={"slug": "x", "name": "x"}).status_code == 403
    p = create_project(admin_api, e["id"], "P01")
    listed = att.get(f"/api/v1/events/{e['id']}/projects").json()
    assert listed[0]["stand_token"] is None  # secrets only for organizers
    assert admin_api.get(f"/api/v1/events/{e['id']}/projects").json()[0]["stand_token"] == p["stand_token"]


def test_two_events_independent(admin_api):
    a, b = create_event(admin_api, "a1"), create_event(admin_api, "b1")
    create_project(admin_api, a["id"], "P01")
    create_project(admin_api, b["id"], "P01")  # same code allowed in another event
    create_course(admin_api, a["id"], "Química")
    create_course(admin_api, b["id"], "Química")
    open_event(admin_api, a["id"])
    assert admin_api.get(f"/api/v1/events/{b['id']}").json()["status"] == "draft"


def test_duplicate_copies_configuration_only(admin_api, db):
    e = create_event(admin_api, "origem", ranking_min_evaluations=7)
    c = create_course(admin_api, e["id"], "Design")
    p = create_project(admin_api, e["id"], "P01", course_id=c, criteria=["A", "B"])
    admin_api.post(f"/api/v1/events/{e['id']}/projects/{p['id']}/team-token")
    db.add(Passport(event_id=e["id"], code="MD-COPY1"))
    db.commit()
    r = admin_api.post(f"/api/v1/events/{e['id']}/duplicate", json={"slug": "copia", "name": "Cópia"})
    assert r.status_code == 201
    new = r.json()
    assert new["ranking_min_evaluations"] == 7 and new["status"] == "draft"
    projects = admin_api.get(f"/api/v1/events/{new['id']}/projects").json()
    assert len(projects) == 1 and projects[0]["code"] == "P01"
    assert projects[0]["stand_token"] != p["stand_token"] and projects[0]["has_team_access"] is False
    assert [c["label"] for c in projects[0]["scheme"]["criteria"]] == ["A", "B"]
    courses = admin_api.get(f"/api/v1/events/{new['id']}/courses").json()
    assert courses == [{"id": courses[0]["id"], "name": "Design", "projects": 1}]
    assert projects[0]["course_id"] == courses[0]["id"]
    assert db.scalars(select(Passport).where(Passport.event_id == new["id"])).all() == []


def test_members(admin_api, make_user):
    e = create_event(admin_api)
    make_user("t@example.org")
    url = f"/api/v1/events/{e['id']}/members"
    assert admin_api.post(url, json={"email": "t@example.org", "role": "team"}).status_code == 400
    assert admin_api.post(url, json={"email": "nobody@example.org", "role": "attendant"}).status_code == 404
    assert admin_api.post(url, json={"email": "t@example.org", "role": "attendant"}).status_code == 201
    assert admin_api.post(url, json={"email": "t@example.org", "role": "attendant"}).status_code == 409
    mid = admin_api.get(url).json()[0]["id"]
    assert admin_api.delete(f"{url}/{mid}").status_code == 204
    assert admin_api.get(url).json() == []
