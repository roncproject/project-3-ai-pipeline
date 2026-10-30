"""Tests for UI serving + public-exposure hardening (UI spec v1.1.0)."""
from __future__ import annotations

import pytest

import app.main as main_mod
from app.security import RateLimiter
from tests.test_consumer import make_client, make_settings


@pytest.fixture()
def fake_ui(tmp_path, monkeypatch):
    ui = tmp_path / "ui"
    (ui / "assets").mkdir(parents=True)
    (ui / "index.html").write_text('<!doctype html><div id="root"></div><script src="/assets/index-abc.js"></script>')
    (ui / "assets" / "index-abc.js").write_text("console.log('ui')")
    monkeypatch.setattr(main_mod, "UI_DIR", ui)
    return ui


def test_dashboard_and_assets_served(fake_ui):
    with make_client(make_settings()) as c:
        r = c.get("/")
        assert r.status_code == 200 and 'id="root"' in r.text
        assert r.headers["cache-control"] == "no-store"
        a = c.get("/assets/index-abc.js")
        assert a.status_code == 200 and "immutable" in a.headers["cache-control"]
        assert "Project 3 AI Pipeline" in c.get("/classic").text


def test_missing_build_shows_help(tmp_path, monkeypatch):
    monkeypatch.setattr(main_mod, "UI_DIR", tmp_path / "nope")
    with make_client(make_settings()) as c:
        assert "React dashboard not built" in c.get("/").text


def test_security_headers(fake_ui):
    with make_client(make_settings()) as c:
        h = c.get("/").headers
        assert "script-src 'self';" in h["content-security-policy"]
        assert "frame-ancestors 'none'" in h["content-security-policy"]
        assert h["x-frame-options"] == "DENY" and h["x-content-type-options"] == "nosniff"
        assert h["referrer-policy"] == "no-referrer"
        assert "'unsafe-inline'" in c.get("/classic").headers["content-security-policy"].split("script-src")[1].split(";")[0]
        assert c.get("/api/status").headers["cache-control"] == "no-store"


def test_production_fails_closed_without_key():
    s = make_settings(app_env="production", require_api_key=True, enable_docs=False, api_key=None)
    with make_client(s) as c:
        assert c.get("/health").status_code == 200  # EB / Docker health checks keep working
        r = c.post("/api/process", json={"text": "x"})
        assert r.status_code == 503 and "X_ADMIN_TOKEN" in r.json()["detail"]
        assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404


def test_production_with_key():
    s = make_settings(app_env="production", require_api_key=True, enable_docs=False, api_key="x" * 32)
    with make_client(s) as c:
        assert c.post("/api/process", json={"text": "x"}).status_code == 401
        assert c.post("/api/process", json={"text": "x"}, headers={"X-API-Key": "x" * 32}).status_code == 200


def test_docs_enabled_in_development():
    with make_client(make_settings(enable_docs=True)) as c:
        assert c.get("/docs").status_code == 200
        assert "content-security-policy" not in c.get("/docs").headers  # Swagger needs its CDN


def test_rate_limit_per_client():
    with make_client(make_settings(rate_limit_per_minute=3, trust_cf_connecting_ip=True)) as c:
        codes = [c.get("/api/status", headers={"CF-Connecting-IP": "1.1.1.1"}).status_code for _ in range(4)]
        assert codes == [200, 200, 200, 429]
        r = c.get("/api/status", headers={"CF-Connecting-IP": "1.1.1.1"})
        assert int(r.headers["retry-after"]) > 0
        assert c.get("/api/status", headers={"CF-Connecting-IP": "2.2.2.2"}).status_code == 200  # other client
        assert c.get("/health").status_code == 200  # never limited


def test_cf_header_ignored_unless_trusted():
    with make_client(make_settings(rate_limit_per_minute=2, trust_cf_connecting_ip=False)) as c:
        codes = [c.get("/api/status", headers={"CF-Connecting-IP": f"9.9.9.{i}"}).status_code for i in range(3)]
        assert codes[-1] == 429  # spoofed header does not create fresh buckets


def test_rate_limiter_window_and_memory_cap():
    rl = RateLimiter(per_minute=1, max_clients=3)
    assert rl.allow("a", now=0)[0] and not rl.allow("a", now=10)[0]
    assert rl.allow("a", now=61)[0]  # new window
    for i in range(10):
        rl.allow(f"ip{i}", now=61)
    assert len(rl._buckets) <= 3


def test_process_returns_spec_aliases():
    with make_client(make_settings()) as c:
        body = c.post("/api/process", json={"text": "Where is the museum?", "labels": ["monument", "art"]}).json()
        assert body["classification"] == body["decision"]
        assert body["confidence"] == body["decision"]["confidence"]
        assert body["response"] == body["generation"]["text"]
