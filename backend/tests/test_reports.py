import csv
import io

from openpyxl import load_workbook

from app import devseed
from app.database.models import Event
from tests.helpers import create_event, create_project, evaluate, member_api, open_event, ready_visitor


def test_indicators_reconcile_with_database(admin_api, db):
    report, _ = devseed.seed(db, "fim-da-mostra")
    eid = report.event_id
    ind = admin_api.get(f"/api/v1/events/{eid}/reports/indicators").json()
    assert ind["issued"] == 40 and ind["completed"] == 30 and ind["completion_pct"] == 75.0
    assert ind["evaluations"] == report.counts["evaluations"]["imported"]
    assert sum(h["evaluations"] for h in ind["evaluations_by_hour"]) == ind["evaluations"]
    assert sum(ind["score_distribution"].values()) > 0 and ind["peak_hour"] is not None
    assert sum(c["evaluations"] for c in ind["by_course"]) == ind["evaluations"]
    assert ind["completion_target_pct"] == 60


def test_csv_xlsx_pdf_exports(admin_api, db):
    report, _ = devseed.seed(db, "ranking")
    eid = report.event_id
    slug = db.get(Event, eid).slug
    r = admin_api.get(f"/api/v1/events/{eid}/exports/ranking.csv")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert f'filename="{slug}-ranking.csv"' in r.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][0] == "posicao" and rows[1][:2] == ["1", "P03"]
    x = admin_api.get(f"/api/v1/events/{eid}/exports/evaluations.xlsx")
    ws = load_workbook(io.BytesIO(x.content)).active
    assert ws.max_row == 1 + report.counts["evaluations"]["imported"]
    assert "MD-" not in str(list(ws.values))  # anonymous
    pdf = admin_api.get(f"/api/v1/events/{eid}/exports/ranking.pdf")
    assert pdf.content.startswith(b"%PDF")
    assert admin_api.get(f"/api/v1/events/{eid}/print/posters.pdf").content.startswith(b"%PDF")
    cards = admin_api.get(f"/api/v1/events/{eid}/print/passports.pdf?status=issued")
    assert cards.status_code == 200 and cards.content.startswith(b"%PDF")


def test_formula_injection_neutralized(admin_api, new_client):
    e = create_event(admin_api)
    admin_api.post(
        f"/api/v1/events/{e['id']}/projects",
        json={"code": "P01", "title": '=HYPERLINK("http://x")', "criteria": [{"label": "a"}]},
    )
    r = admin_api.get(f"/api/v1/events/{e['id']}/exports/projects.csv")
    row = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))[1]
    assert row[1].startswith("'=")
    x = admin_api.get(f"/api/v1/events/{e['id']}/exports/projects.xlsx")
    assert load_workbook(io.BytesIO(x.content)).active["B2"].value.startswith("'=")


def test_exports_authorization_and_isolation(admin_api, new_client, make_user):
    a, b = create_event(admin_api, "ev-a"), create_event(admin_api, "ev-b")
    att = member_api(admin_api, new_client, make_user, a["id"], "attendant", "att@example.org")
    org_a = member_api(admin_api, new_client, make_user, a["id"], "organizer", "org@example.org")
    assert att.get(f"/api/v1/events/{a['id']}/exports/passports.csv").status_code == 403
    assert att.get(f"/api/v1/events/{a['id']}/reports/indicators").status_code == 403
    assert org_a.get(f"/api/v1/events/{b['id']}/exports/ranking.csv").status_code == 404
    assert org_a.get(f"/api/v1/events/{a['id']}/exports/unknown.csv").status_code == 422


def test_team_export_own_project(admin_api, new_client):
    e = create_event(admin_api)
    p1, p2 = create_project(admin_api, e["id"], "P01"), create_project(admin_api, e["id"], "P02")
    open_event(admin_api, e["id"])
    v, _ = ready_visitor(admin_api, new_client, e["id"])
    evaluate(v, p1["stand_token"], [5, 5, 5])
    evaluate(v, p2["stand_token"], [1, 1, 1])
    tok = admin_api.post(f"/api/v1/events/{e['id']}/projects/{p1['id']}/team-token").json()["team_token"]
    team = new_client()
    team.post("/api/v1/team/session", json={"token": tok})
    rows = list(csv.reader(io.StringIO(team.get("/api/v1/team/export.csv").content.decode("utf-8-sig"))))
    assert len(rows) == 2 and rows[1][:2] == ["5 5 5", "15"]


def test_export_representative_volume(admin_api, db):
    report, _ = devseed.seed(db, "lotado")
    r = admin_api.get(f"/api/v1/events/{report.event_id}/exports/evaluations.csv")
    lines = r.content.decode("utf-8-sig").strip().splitlines()
    assert len(lines) - 1 == report.counts["evaluations"]["imported"] > 1500
