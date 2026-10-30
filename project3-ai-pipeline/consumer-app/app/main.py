"""AI Consumer App - the only client of the private AI engines.

GET  /                   React dashboard (built from ../frontend into static/ui)
GET  /classic            original lightweight HTML test console
GET  /health             liveness of this container (always 200 when the process is up)
GET  /api/status         readiness of both engines + queue statistics
POST /api/process        run the pipeline synchronously
POST /api/classify       System 1 only (Laya decision)
POST /api/generate       System 2 only (SmolLM chat)
POST /api/jobs           enqueue input (async), returns job id           -> 202
GET  /api/jobs/{id}      poll job status/result
If API_KEY is set, every /api/* call needs header "X-API-Key: <key>".
In production (APP_ENV/NODE_ENV=production) a missing API_KEY blocks /api/* with 503 (fail closed),
/docs is disabled, and /api/* is rate limited per client IP.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .config import Settings, get_settings
from .engines import EngineError, Engines
from .pipeline import JobQueue, Pipeline
from .security import RateLimiter, apply_security_headers, client_ip

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("consumer")
STATIC = Path(__file__).parent / "static"
UI_DIR = STATIC / "ui"
UI_MISSING = """<!doctype html><meta charset="utf-8"><title>UI not built</title>
<body style="font-family:monospace;background:#000;color:#0f0;padding:24px">
<h1>React dashboard not built</h1><p>The Docker image builds it automatically. For a local
Python run: <code>cd frontend &amp;&amp; npm ci &amp;&amp; npm run build</code>.
The classic console is at <a style="color:#0f0" href="/classic">/classic</a>.</p></body>"""


class ProcessRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    labels: list[str] | None = Field(None, max_length=10)
    generate: bool = True


class ClassifyRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=20000)
    labels: list[str] | None = Field(None, max_length=10)
    multi_label: bool = False


class GenerateRequest(BaseModel):
    prompt: str = Field(..., min_length=1, max_length=20000)
    system: str | None = None
    max_tokens: int | None = Field(None, ge=1, le=1024)
    temperature: float | None = Field(None, ge=0, le=2)


def create_app(settings: Settings | None = None, engines: Engines | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        eng = engines or Engines(settings.laya_api_url, settings.llama_api_url, settings.request_timeout)
        pipeline = Pipeline(settings, eng)
        jobs = JobQueue(settings, pipeline)
        jobs.start()
        app.state.engines, app.state.pipeline, app.state.jobs = eng, pipeline, jobs
        yield
        await jobs.stop()
        await eng.aclose()

    docs = settings.enable_docs
    app = FastAPI(title="Project 3 - AI Consumer App", version="1.1.0", lifespan=lifespan,
                  docs_url="/docs" if docs else None, redoc_url=None,
                  openapi_url="/openapi.json" if docs else None)

    if settings.require_api_key and not settings.api_key:
        log.error("REQUIRE_API_KEY is on but API_KEY is empty (set X_ADMIN_TOKEN): /api/* will answer 503")
    elif not settings.api_key:
        log.warning("API_KEY is not set: /api/* is open. Fine on a laptop, never on a public port.")
    elif len(settings.api_key) < 24:
        log.warning("API_KEY is shorter than 24 characters; use a long random token in production")

    limiter = RateLimiter(settings.rate_limit_per_minute)

    @app.middleware("http")
    async def edge(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/"):
            ok, retry = limiter.allow(client_ip(request, settings.trust_cf_connecting_ip))
            if not ok:
                resp = JSONResponse({"detail": "Rate limit exceeded"}, status_code=429,
                                    headers={"Retry-After": str(retry)})
                apply_security_headers(path, resp.headers, docs)
                return resp
        resp = await call_next(request)
        apply_security_headers(path, resp.headers, docs)
        return resp

    def require_key(request: Request, x_api_key: str | None = Header(default=None)) -> None:
        if not settings.api_key:
            if settings.require_api_key:
                raise HTTPException(503, detail="API key not configured on the server (set X_ADMIN_TOKEN)")
            return
        if not (x_api_key and secrets.compare_digest(x_api_key.encode(), settings.api_key.encode())):
            log.warning("rejected /api call from %s (bad or missing X-API-Key)",
                        client_ip(request, settings.trust_cf_connecting_ip))
            raise HTTPException(401, detail="Missing or invalid X-API-Key")

    guarded = [Depends(require_key)]

    @app.get("/", include_in_schema=False)
    async def dashboard():
        index = UI_DIR / "index.html"
        return FileResponse(index) if index.exists() else HTMLResponse(UI_MISSING)

    @app.get("/classic", include_in_schema=False)
    async def classic_console():
        return FileResponse(STATIC / "index.html")

    if (UI_DIR / "assets").is_dir():
        app.mount("/assets", StaticFiles(directory=UI_DIR / "assets"), name="assets")

    @app.get("/health")
    async def health():
        return {"status": "ok"}

    @app.get("/api/status", dependencies=guarded)
    async def status():
        engines_health = await app.state.engines.health()
        ready = all(e["ok"] for e in engines_health.values())
        return {"ready": ready, "engines": engines_health, "jobs": app.state.jobs.stats(),
                "config": {"labels": settings.labels, "confidence_threshold": settings.confidence_threshold,
                           "auth": bool(settings.api_key), "env": settings.app_env, "webhook": bool(settings.output_webhook_url)}}

    @app.post("/api/process", dependencies=guarded)
    async def process(req: ProcessRequest):
        return await app.state.pipeline.run(req.text, req.labels, req.generate)

    @app.post("/api/classify", dependencies=guarded)
    async def classify(req: ClassifyRequest):
        try:
            return await app.state.engines.classify(req.text, req.labels or settings.labels, req.multi_label)
        except EngineError as exc:
            raise HTTPException(502, detail=str(exc)) from exc

    @app.post("/api/generate", dependencies=guarded)
    async def generate(req: GenerateRequest):
        msgs = [{"role": "system", "content": req.system or settings.system_prompt},
                {"role": "user", "content": req.prompt}]
        try:
            return await app.state.engines.chat(msgs, req.max_tokens or settings.llm_max_tokens,
                                                settings.llm_temperature if req.temperature is None else req.temperature)
        except EngineError as exc:
            raise HTTPException(502, detail=str(exc)) from exc

    @app.post("/api/jobs", status_code=202, dependencies=guarded)
    async def submit(req: ProcessRequest):
        try:
            job = app.state.jobs.submit(req.text, req.labels, req.generate)
        except asyncio.QueueFull as exc:
            raise HTTPException(429, detail="Job queue full, retry later") from exc
        return {"id": job["id"], "status": job["status"], "poll": f"/api/jobs/{job['id']}"}

    @app.get("/api/jobs/{job_id}", dependencies=guarded)
    async def get_job(job_id: str):
        job = app.state.jobs.get(job_id)
        if not job:
            raise HTTPException(404, detail="Unknown job id (it may have been evicted)")
        return job

    return app


app = create_app()
