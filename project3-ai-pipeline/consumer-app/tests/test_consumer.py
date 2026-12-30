"""Consumer-app tests with in-process fake engines (no network, no models)."""
from __future__ import annotations

import time

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.engines import Engines
from app.main import create_app
from app.mock_llama import app as mock_llama_app


def fake_laya(confidence: float = 0.9, fail: bool = False) -> FastAPI:
    app = FastAPI()

    @app.get("/health")
    def health():
        return {"status": "ready"}

    @app.post("/predict")
    def predict(body: dict):
        if fail:
            return httpx.Response(500)  # noqa - never reached; see status_code below
        labels = body["labels"]
        rest = (1 - confidence) / max(1, len(labels) - 1)
        scores = {labels[0]: confidence, **{l: rest for l in labels[1:]}}
        return {"label": labels[0], "confidence": confidence, "scores": scores, "multi_label": False,
                "model": "fake", "latency_ms": 1.0}

    if fail:
        @app.middleware("http")
        async def boom(request, call_next):  # every request fails with 503
            from fastapi.responses import JSONResponse
            return JSONResponse({"detail": "loading"}, status_code=503)
    return app


def make_settings(**kw) -> Settings:
    s = Settings()
    defaults = {"laya_api_url": "http://laya/predict", "llama_api_url": "http://llama/v1/chat/completions",
                "api_key": None, "output_webhook_url": None}
    for k, v in {**defaults, **kw}.items():
        object.__setattr__(s, k, v)
    return s


def make_client(settings: Settings, laya_app: FastAPI | None = None, llama_app: FastAPI | None = mock_llama_app):
    laya_t = httpx.ASGITransport(app=laya_app or fake_laya())
    llama_t = (httpx.ASGITransport(app=llama_app) if llama_app
               else httpx.MockTransport(lambda req: (_ for _ in ()).throw(httpx.ConnectError("down", request=req))))
    engines = Engines(settings.laya_api_url, settings.llama_api_url, 10,
                      laya_client=httpx.AsyncClient(transport=laya_t),
                      llama_client=httpx.AsyncClient(transport=llama_t))
    return TestClient(create_app(settings, engines))


def test_console_and_health():
    with make_client(make_settings()) as c:
        assert c.get("/health").json() == {"status": "ok"}
        assert "Project 3 AI Pipeline" in c.get("/classic").text


def test_status_reports_engines():
    with make_client(make_settings()) as c:
        s = c.get("/api/status").json()
        assert s["ready"] is True
        assert s["engines"]["laya-engine"]["ok"] and s["engines"]["llama-engine"]["ok"]


def test_full_pipeline_routes_by_label():
    with make_client(make_settings()) as c:
        r = c.post("/api/process", json={"text": "Where is my order?", "labels": ["question", "complaint"]})
        body = r.json()
        assert r.status_code == 200 and body["status"] == "ok"
        assert body["route"] == "question"
        assert "route=question" in body["generation"]["text"]
        assert set(body["timings_ms"]) == {"decision", "generation", "total"}


def test_low_confidence_becomes_uncertain():
    with make_client(make_settings(confidence_threshold=0.8), laya_app=fake_laya(confidence=0.4)) as c:
        body = c.post("/api/process", json={"text": "hmm"}).json()
        assert body["route"] == "uncertain" and "route=uncertain" in body["generation"]["text"]


def test_llama_down_gives_partial_result():
    with make_client(make_settings(), llama_app=None) as c:
        body = c.post("/api/process", json={"text": "hello"}).json()
        assert body["status"] == "partial" and body["decision"] and body["generation"] is None
        assert "llama-engine unreachable" in body["errors"][0]
        assert c.get("/api/status").json()["ready"] is False


def test_laya_down_still_generates():
    with make_client(make_settings(), laya_app=fake_laya(fail=True)) as c:
        body = c.post("/api/process", json={"text": "hello"}).json()
        assert body["status"] == "partial" and body["route"] == "unclassified"
        assert "503" in body["errors"][0] and body["generation"]["text"]


def test_classify_and_generate_endpoints():
    with make_client(make_settings()) as c:
        assert c.post("/api/classify", json={"text": "x", "labels": ["a", "b"]}).json()["label"] == "a"
        g = c.post("/api/generate", json={"prompt": "hi"}).json()
        assert g["text"].startswith("[mock-llm]")
    with make_client(make_settings(), llama_app=None) as c:
        assert c.post("/api/generate", json={"prompt": "hi"}).status_code == 502


def test_async_jobs_roundtrip():
    with make_client(make_settings()) as c:
        r = c.post("/api/jobs", json={"text": "Please add dark mode"})
        assert r.status_code == 202
        job_id = r.json()["id"]
        for _ in range(50):
            job = c.get(f"/api/jobs/{job_id}").json()
            if job["status"] in ("done", "failed"):
                break
            time.sleep(0.05)
        assert job["status"] == "done" and job["result"]["generation"]["text"]
        assert c.get("/api/jobs/nope").status_code == 404


def test_queue_full_returns_429():
    import asyncio
    slow = FastAPI()

    @slow.post("/v1/chat/completions")
    async def chat(body: dict):
        await asyncio.sleep(2)
        return {"choices": [{"message": {"content": "slow"}}]}

    with make_client(make_settings(job_queue_max=1, job_workers=1), llama_app=slow) as c:
        codes = [c.post("/api/jobs", json={"text": f"t{i}"}).status_code for i in range(20)]
        assert 429 in codes and codes[0] == 202


def test_api_key_enforced():
    with make_client(make_settings(api_key="s3cret")) as c:
        assert c.get("/health").status_code == 200  # liveness stays open for Docker/EB
        assert c.post("/api/process", json={"text": "x"}).status_code == 401
        assert c.post("/api/process", json={"text": "x"}, headers={"X-API-Key": "wrong"}).status_code == 401
        assert c.post("/api/process", json={"text": "x"}, headers={"X-API-Key": "s3cret"}).status_code == 200


def test_validation():
    with make_client(make_settings()) as c:
        assert c.post("/api/process", json={"text": ""}).status_code == 422
        assert c.post("/api/generate", json={"prompt": "x", "max_tokens": 99999}).status_code == 422


def test_jobs_survive_restart(tmp_path):
    """#7: finished jobs stay readable and unfinished ones are re-queued after a restart."""
    from app.pipeline import JobQueue, Pipeline
    db = str(tmp_path / "jobs.db")
    s = make_settings(job_db_path=db)
    engines = Engines(s.laya_api_url, s.llama_api_url, 10)

    first = JobQueue(s, Pipeline(s, engines))
    first._open_db()                      # simulate a process that queued work then died
    import asyncio

    async def go():
        first.queue = asyncio.Queue(maxsize=10)
        a = first.submit("pending job", None, False)
        b = first.submit("finished job", None, False)
        b["status"], b["result"] = "done", {"status": "ok"}
        first._save(b)
        first._db.close()
        return a["id"], b["id"]

    a_id, b_id = asyncio.run(go())

    async def restart():
        second = JobQueue(s, Pipeline(s, engines))
        second.start()
        try:
            return second.get(a_id)["status"], second.get(b_id)["status"], second.queue.qsize()
        finally:
            await second.stop()

    assert asyncio.run(restart()) == ("queued", "done", 1)
