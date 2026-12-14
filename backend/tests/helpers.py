"""Shared builders for API tests."""

from __future__ import annotations

from tests.conftest import Api, login

D3 = ["Clareza da explicação", "Criatividade da proposta", "Relevância ou utilidade"]


def create_event(api: Api, slug: str = "mostra-2026", **settings) -> dict:
    r = api.post("/api/v1/events", json={"slug": slug, "name": f"Mostra {slug}", **settings})
    assert r.status_code == 201, r.text
    return r.json()


def open_event(api: Api, event_id: int) -> None:
    r = api.post(f"/api/v1/events/{event_id}/status", json={"status": "open"})
    assert r.status_code == 200, r.text


def create_project(api: Api, event_id: int, code: str, criteria=None, **fields) -> dict:
    body = {"code": code, "title": f"Projeto {code}", "criteria": [{"label": c} for c in (criteria or D3)], **fields}
    r = api.post(f"/api/v1/events/{event_id}/projects", json=body)
    assert r.status_code == 201, r.text
    return r.json()


def create_course(api: Api, event_id: int, name: str) -> int:
    r = api.post(f"/api/v1/events/{event_id}/courses", json={"name": name})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def member_api(admin: Api, new_client, make_user, event_id: int, role: str, email: str, project_id=None) -> Api:
    make_user(email)
    r = admin.post(f"/api/v1/events/{event_id}/members", json={"email": email, "role": role, "project_id": project_id})
    assert r.status_code == 201, r.text
    api = new_client()
    login(api, email)
    return api


def issue(api: Api, event_id: int, n: int = 1) -> list[dict]:
    r = api.post(f"/api/v1/events/{event_id}/passports", json={"quantity": n})
    assert r.status_code == 201, r.text
    return r.json()


def deliver(api: Api, event_id: int, passport_id: int, school_id=None, class_id=None) -> dict:
    r = api.post(
        f"/api/v1/events/{event_id}/passports/{passport_id}/delivery",
        json={"school_id": school_id, "class_id": class_id},
    )
    assert r.status_code == 200, r.text
    return r.json()


def visitor(new_client, code: str) -> Api:
    v = new_client()
    r = v.post("/api/v1/visitor/session", json={"code": code})
    assert r.status_code == 200, r.text
    return v


def ready_visitor(admin: Api, new_client, event_id: int, school_id=None, class_id=None) -> tuple[Api, dict]:
    p = issue(admin, event_id)[0]
    deliver(admin, event_id, p["id"], school_id, class_id)
    return visitor(new_client, p["code"]), p


def evaluate(v: Api, stand_token: str, scores):
    return v.post("/api/v1/visitor/evaluations", json={"stand_token": stand_token, "scores": scores})
