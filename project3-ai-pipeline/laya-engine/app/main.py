"""Laya AI engine - "System 1" probabilistic decision service.

POST /predict   {"text": "...", "labels": [...]}  ->  label + probability per label
GET  /health    200 when the model is loaded, 503 while loading / on error
GET  /info      active configuration

Private service: only reachable on the internal Docker network (no published port).
"""
from __future__ import annotations

import logging
import threading
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from .backends import Backend, MockZeroShot, OnnxZeroShot
from .config import Settings, get_settings
from .download import ensure_files, repo_cache_dir

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("laya")


class EngineState:
    def __init__(self) -> None:
        self.status = "starting"
        self.error: str | None = None
        self.backend: Backend | None = None
        self.loaded_at: float | None = None
        self.lock = threading.Lock()  # one inference at a time: bounded CPU + RAM


def load_backend(settings: Settings, state: EngineState, retry_seconds: float | None = None) -> None:
    """Load the backend. With retry_seconds, keep retrying (e.g. HF CDN unreachable at boot)."""
    while True:
        _load_once(settings, state)
        if state.status != "error" or not retry_seconds or settings.backend not in ("onnx",):
            return
        log.warning("retrying model load in %.0fs", retry_seconds)
        time.sleep(retry_seconds)


def _load_once(settings: Settings, state: EngineState) -> None:
    try:
        state.error = None
        if settings.backend == "mock":
            state.backend = MockZeroShot()
        elif settings.backend == "onnx":
            state.status = "downloading"
            model_dir = repo_cache_dir(settings.model_dir, settings.model_repo)
            ensure_files(settings.model_repo, ["config.json", "tokenizer.json", settings.onnx_file], model_dir,
                         revision=settings.model_revision, endpoint=settings.hf_endpoint, token=settings.hf_token,
                         fallback_endpoint=settings.hf_endpoint_fallback)
            state.status = "loading"
            state.backend = OnnxZeroShot(model_dir, settings.onnx_file, settings.max_length, settings.threads,
                                         name=f"onnx:{settings.model_repo}/{settings.onnx_file}")
        else:
            raise ValueError(f"Unknown LAYA_BACKEND '{settings.backend}' (use 'onnx' or 'mock')")
        state.status = "ready"
        state.loaded_at = time.time()
        log.info("backend ready: %s", state.backend.name)
    except Exception as exc:  # noqa: BLE001
        state.status = "error"
        state.error = str(exc)
        log.exception("backend failed to load")


class PredictRequest(BaseModel):
    text: str = Field(..., min_length=1, description="Input text to classify")
    labels: list[str] | None = Field(None, description="Candidate labels; defaults to LAYA_DEFAULT_LABELS")
    multi_label: bool = Field(False, description="Score labels independently instead of as one distribution")
    hypothesis_template: str | None = Field(None, description="Must contain '{}' - e.g. 'This text is about {}.'")


class PredictResponse(BaseModel):
    label: str
    confidence: float
    scores: dict[str, float]
    multi_label: bool
    model: str
    latency_ms: float


def create_app(settings: Settings | None = None, load_in_background: bool = True) -> FastAPI:
    settings = settings or get_settings()
    state = EngineState()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if load_in_background:
            # Load in a thread so the container is "up" (and reports status) while downloading.
            threading.Thread(target=load_backend, args=(settings, state, settings.load_retry_seconds),
                             daemon=True).start()
        else:
            load_backend(settings, state)
        yield

    app = FastAPI(title="Laya AI Engine", version="1.0.0", lifespan=lifespan)
    app.state.engine = state
    app.state.settings = settings

    @app.get("/health")
    def health():
        body = {"status": state.status, "backend": settings.backend}
        if state.error:
            body["error"] = state.error
        return JSONResponse(body, status_code=200 if state.status == "ready" else 503)

    @app.get("/info")
    def info():
        return {
            "status": state.status,
            "backend": state.backend.name if state.backend else settings.backend,
            "model_repo": settings.model_repo,
            "onnx_file": settings.onnx_file,
            "default_labels": settings.default_labels,
            "hypothesis_template": settings.hypothesis_template,
            "max_length": settings.max_length,
            "threads": settings.threads,
        }

    @app.post("/predict", response_model=PredictResponse)
    def predict(req: PredictRequest):  # sync def -> runs in FastAPI's thread pool
        if state.status != "ready" or state.backend is None:
            raise HTTPException(503, detail=f"Engine not ready (status={state.status})")
        labels = [l.strip() for l in (req.labels if req.labels is not None else settings.default_labels) if l and l.strip()]
        labels = list(dict.fromkeys(labels))  # dedupe, keep order
        if not labels:
            raise HTTPException(422, detail="At least one label is required")
        if len(labels) > settings.max_labels:
            raise HTTPException(422, detail=f"Too many labels (max {settings.max_labels})")
        template = req.hypothesis_template or settings.hypothesis_template
        if "{}" not in template:
            raise HTTPException(422, detail="hypothesis_template must contain '{}'")
        text = req.text[: settings.max_text_chars]

        t0 = time.perf_counter()
        with state.lock:
            scores = state.backend.predict(text, labels, template, req.multi_label)
        latency = (time.perf_counter() - t0) * 1000
        ordered = dict(sorted(scores.items(), key=lambda kv: kv[1], reverse=True))
        best = next(iter(ordered))
        return PredictResponse(label=best, confidence=round(ordered[best], 6),
                               scores={k: round(v, 6) for k, v in ordered.items()},
                               multi_label=req.multi_label, model=state.backend.name,
                               latency_ms=round(latency, 2))

    return app


app = create_app()
