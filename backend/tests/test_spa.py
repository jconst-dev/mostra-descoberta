"""Same-origin SPA serving: assets, fallback routing and API isolation."""

from fastapi.testclient import TestClient

from app.main import create_app
from tests.conftest import make_settings


def _client(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<!doctype html><div id=root></div>")
    (tmp_path / "assets" / "app-abc.js").write_text("console.log(1)")
    (tmp_path / "sw.js").write_text("// sw")
    (tmp_path.parent / "secret.txt").write_text("nope")
    return TestClient(create_app(make_settings(static_dir=str(tmp_path))))


def test_spa_routes_and_assets(tmp_path):
    c = _client(tmp_path)
    for path in ("/", "/admin", "/equipe", "/avaliar"):
        r = c.get(path)
        assert r.status_code == 200 and "id=root" in r.text
        assert r.headers["cache-control"] == "no-cache"
        assert "content-security-policy" in r.headers
    r = c.get("/assets/app-abc.js")
    assert r.status_code == 200 and "immutable" in r.headers["cache-control"]
    assert c.get("/sw.js").headers["cache-control"] == "no-cache"
    assert c.get("/assets/missing.js").status_code == 404
    assert c.get("/favicon.ico").status_code == 404


def test_spa_never_shadows_api_or_escapes_root(tmp_path):
    c = _client(tmp_path)
    r = c.get("/api/v1/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert c.get("/api/v1/health").json()["status"] == "ok"
    assert "nope" not in c.get("/..%2Fsecret.txt").text
    assert "nope" not in c.get("/assets/../../secret.txt").text
