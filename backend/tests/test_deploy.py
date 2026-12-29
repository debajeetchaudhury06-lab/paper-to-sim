"""The deployed server: who may use the Claude key, and one server for site and API."""

import importlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import app.access as access
from app.main import app

ROOT = Path(__file__).resolve().parents[2]
PDF = {"file": ("x.pdf", b"not a pdf", "application/pdf")}


@pytest.fixture
def locked(monkeypatch):
    monkeypatch.setattr(access, "WRONG_CODE_DELAY_S", 0)
    monkeypatch.setenv("ACCESS_CODE", "abcd-efgh-jkmn")
    monkeypatch.setattr(access.papers, "_used", 0)
    return TestClient(app)


def test_local_run_is_open(monkeypatch):
    monkeypatch.delenv("ACCESS_CODE", raising=False)
    monkeypatch.delenv("K_SERVICE", raising=False)
    c = TestClient(app)
    assert c.get("/access").json() == {"required": False, "ok": True}
    assert c.post("/extract", files=PDF).status_code == 400  # past the guard, refused as not a PDF


def test_every_call_that_spends_money_needs_the_code(locked):
    from app.main import EXAMPLES

    ask = {"spec": EXAMPLES["pendulum"].model_dump(), "question": "hi"}
    for headers in ({}, {"X-Access-Code": "wrong"}, {"X-Access-Code": ""}, {"X-Access-Code": "abcd-efgh-jkm"}):
        assert locked.post("/extract", files=PDF, headers=headers).status_code == 401
        assert locked.post("/ask", json=ask, headers=headers).status_code == 401
    good = {"X-Access-Code": "abcd-efgh-jkmn"}
    assert locked.post("/extract", files=PDF, headers=good).status_code == 400
    assert locked.get("/access").json() == {"required": True, "ok": False}
    assert locked.get("/access", headers=good).json() == {"required": True, "ok": True}


def test_only_guarded_routes_can_reach_claude():
    """If someone adds a route that calls Claude, it must be guarded too."""
    source = (ROOT / "backend" / "app" / "main.py").read_text()
    callers = [b for b in re.split(r"(?=@app\.)", source) if re.search(r"\b(extract_spec|ask)\(", b)]
    assert len(callers) == 2 and all("_guard)" in b for b in callers)


def test_demos_stay_open(locked):
    assert locked.get("/examples").status_code == 200
    assert locked.post("/simulate", json={}).status_code == 200


def test_cloud_run_without_a_code_refuses(monkeypatch):
    monkeypatch.delenv("ACCESS_CODE", raising=False)
    monkeypatch.setenv("K_SERVICE", "specphys")
    assert TestClient(app).post("/extract", files=PDF).status_code == 503


def test_daily_limit(locked, monkeypatch):
    monkeypatch.setenv("DAILY_PAPERS", "2")
    good = {"X-Access-Code": "abcd-efgh-jkmn"}
    codes = [locked.post("/extract", files=PDF, headers=good).status_code for _ in range(3)]
    assert codes == [400, 400, 429]
    locked.post("/extract", files=PDF)  # a wrong code does not use up the limit
    monkeypatch.setattr(access.papers, "_day", "2000-01-01")
    assert locked.post("/extract", files=PDF, headers=good).status_code == 400


def test_site_and_api_on_one_server(tmp_path, monkeypatch):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<h1>SpecPhys</h1>")
    (tmp_path / "assets" / "a.js").write_text("x" * 5000)
    monkeypatch.setenv("SITE_DIR", str(tmp_path))
    import app.server as server

    with TestClient(importlib.reload(server).site) as c:
        page, js = c.get("/"), c.get("/assets/a.js")
        assert "SpecPhys" in page.text and page.headers["cache-control"] == "no-cache"
        assert js.headers["content-encoding"] == "gzip" and "immutable" in js.headers["cache-control"]
        assert c.get("/api/health").json() == {"status": "ok"}
        assert c.get("/../backend/.env").status_code == 404 and c.get("/.env").status_code == 404


def test_secrets_never_reach_the_image():
    for name in (".dockerignore", ".gcloudignore"):
        lines = (ROOT / name).read_text().splitlines()
        assert "**/.env" in lines and "**/.env.*" in lines
    assert "ANTHROPIC" not in (ROOT / "Dockerfile").read_text()
