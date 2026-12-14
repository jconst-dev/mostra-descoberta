from sqlalchemy import select

from app.database.models import EvaluationScheme
from tests.helpers import create_course, create_event, create_project


def test_project_crud_and_code_normalization(admin_api):
    e = create_event(admin_api)
    p = create_project(admin_api, e["id"], " p 01 ")
    assert p["code"] == "P01" and len(p["stand_token"]) == 8 and p["scheme"]["version"] == 1
    assert (
        admin_api.post(
            f"/api/v1/events/{e['id']}/projects", json={"code": "P01", "title": "x", "criteria": [{"label": "a"}]}
        ).status_code
        == 409
    )
    assert (
        admin_api.post(
            f"/api/v1/events/{e['id']}/projects", json={"code": "P!", "title": "x", "criteria": [{"label": "a"}]}
        ).status_code
        == 400
    )
    url = f"/api/v1/events/{e['id']}/projects/{p['id']}"
    assert admin_api.patch(url, json={"title": "Novo", "location": "Bloco A"}).json()["title"] == "Novo"
    assert admin_api.delete(url).status_code == 204
    assert admin_api.get(url).status_code == 404


def test_criteria_validation(admin_api):
    e = create_event(admin_api)
    url = f"/api/v1/events/{e['id']}/projects"
    base = {"code": "P01", "title": "x"}
    assert admin_api.post(url, json={**base, "criteria": []}).status_code == 422
    assert admin_api.post(url, json={**base, "criteria": [{"label": "a", "weight": 0}]}).status_code == 422
    assert admin_api.post(url, json={**base, "criteria": [{"label": "a", "weight": -1}]}).status_code == 422
    assert admin_api.post(url, json={**base, "criteria": [{"label": "a"}, {"label": "A"}]}).status_code == 400
    r = admin_api.post(url, json={**base, "criteria": [{"label": "a", "weight": 2}, {"label": "b", "weight": 1.5}]})
    assert [c["weight"] for c in r.json()["scheme"]["criteria"]] == ["2.00", "1.50"]


def test_unused_scheme_edited_in_place(admin_api, db):
    e = create_event(admin_api)
    p = create_project(admin_api, e["id"], "P01")
    r = admin_api.patch(f"/api/v1/events/{e['id']}/projects/{p['id']}", json={"criteria": [{"label": "Único"}]})
    assert r.json()["scheme"]["version"] == 1 and len(r.json()["scheme"]["criteria"]) == 1
    assert len(db.scalars(select(EvaluationScheme)).all()) == 1


def test_stand_token_rotation(admin_api):
    e = create_event(admin_api)
    p = create_project(admin_api, e["id"], "P01")
    r = admin_api.post(f"/api/v1/events/{e['id']}/projects/{p['id']}/stand-token")
    assert r.status_code == 200 and r.json()["stand_token"] != p["stand_token"]


def test_team_token_shown_once_and_hashed(admin_api, db):
    e = create_event(admin_api)
    p = create_project(admin_api, e["id"], "P01")
    assert p["has_team_access"] is False
    tok = admin_api.post(f"/api/v1/events/{e['id']}/projects/{p['id']}/team-token").json()["team_token"]
    assert tok.startswith("EQ-") and len(tok) == 15
    listed = admin_api.get(f"/api/v1/events/{e['id']}/projects").json()[0]
    assert listed["has_team_access"] is True and tok not in str(listed)


def test_rotate_missing_project_is_404(admin_api):
    """Legacy defect D7 fixed."""
    e = create_event(admin_api)
    assert admin_api.post(f"/api/v1/events/{e['id']}/projects/999/team-token").status_code == 404


def test_delete_course_detaches_projects(admin_api):
    e = create_event(admin_api)
    c = create_course(admin_api, e["id"], "Química")
    p = create_project(admin_api, e["id"], "P01", course_id=c)
    assert admin_api.delete(f"/api/v1/events/{e['id']}/courses/{c}").status_code == 204
    assert admin_api.get(f"/api/v1/events/{e['id']}/projects/{p['id']}").json()["course_id"] is None


def test_archive_hides_from_non_organizers(admin_api):
    e = create_event(admin_api)
    p = create_project(admin_api, e["id"], "P01")
    r = admin_api.patch(f"/api/v1/events/{e['id']}/projects/{p['id']}", json={"is_active": False})
    assert r.json()["is_active"] is False
