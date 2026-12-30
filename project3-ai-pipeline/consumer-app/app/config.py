"""Consumer-app configuration (env vars)."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

DEFAULT_ROUTES = {
    # Labels from the UI spec (monument, sight, art, complaint)
    "monument": "The user asks about a monument or historic building. Give a short factual answer and one practical visitor tip.",
    "sight": "The user asks about a sight or attraction. Describe it briefly and suggest a good time to visit.",
    "art": "The user asks about art or a museum. Answer briefly and mention where the work or collection can be seen.",
    # Generic labels
    "question": "Answer the user's question clearly and briefly.",
    "complaint": "Acknowledge the problem with empathy, apologise once, and propose a concrete next step.",
    "request": "Confirm what the user asked for and describe the next steps to fulfil it.",
    "feedback": "Thank the user for the feedback and summarise what you understood.",
    "other": "Reply helpfully and briefly.",
}


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _routes() -> dict[str, str]:
    raw = os.getenv("PIPELINE_ROUTES_JSON")
    if not raw:
        return dict(DEFAULT_ROUTES)
    try:
        data = json.loads(raw)
        return {str(k): str(v) for k, v in data.items()}
    except (ValueError, AttributeError):
        return dict(DEFAULT_ROUTES)


@dataclass(frozen=True)
class Settings:
    llama_api_url: str = field(default_factory=lambda: os.getenv(
        "LLAMA_API_URL", "http://llama-engine:8080/v1/chat/completions"))
    laya_api_url: str = field(default_factory=lambda: os.getenv("LAYA_API_URL", "http://laya-engine:8000/predict"))
    labels: list[str] = field(default_factory=lambda: _csv(os.getenv(
        "PIPELINE_LABELS", "monument,sight,art,complaint")))
    routes: dict[str, str] = field(default_factory=_routes)
    confidence_threshold: float = field(default_factory=lambda: float(os.getenv("CONFIDENCE_THRESHOLD", "0.45")))
    system_prompt: str = field(default_factory=lambda: os.getenv(
        "LLM_SYSTEM_PROMPT", "You are a concise, friendly assistant. Keep answers under 120 words."))
    llm_max_tokens: int = field(default_factory=lambda: int(os.getenv("LLM_MAX_TOKENS", "200")))
    llm_temperature: float = field(default_factory=lambda: float(os.getenv("LLM_TEMPERATURE", "0.3")))
    request_timeout: float = field(default_factory=lambda: float(os.getenv("REQUEST_TIMEOUT_SECONDS", "120")))
    max_input_chars: int = field(default_factory=lambda: int(os.getenv("MAX_INPUT_CHARS", "4000")))
    api_key: str | None = field(default_factory=lambda: os.getenv("API_KEY") or None)
    output_webhook_url: str | None = field(default_factory=lambda: os.getenv("OUTPUT_WEBHOOK_URL") or None)
    job_queue_max: int = field(default_factory=lambda: int(os.getenv("JOB_QUEUE_MAX", "100")))
    job_retention: int = field(default_factory=lambda: int(os.getenv("JOB_RETENTION", "500")))
    # SQLite file that makes the async queue survive restarts ("" = memory only).
    job_db_path: str = field(default_factory=lambda: os.getenv("JOB_DB_PATH", ""))
    job_workers: int = field(default_factory=lambda: int(os.getenv("JOB_WORKERS", "1")))

    # ---- public-exposure hardening (UI spec v1.1.0: port 80 behind Cloudflare) ----------
    # APP_ENV wins; NODE_ENV is accepted too because the UI spec sets NODE_ENV=production.
    app_env: str = field(default_factory=lambda: (os.getenv("APP_ENV") or os.getenv("NODE_ENV") or "development").lower())
    # Fail closed: in production an empty API_KEY blocks /api/* (503) instead of opening it.
    require_api_key: bool = field(default_factory=lambda: _bool("REQUIRE_API_KEY", _is_prod()))
    # Swagger /docs + /openapi.json: handy locally, pure scanner surface in production.
    enable_docs: bool = field(default_factory=lambda: _bool("ENABLE_DOCS", not _is_prod()))
    # Per-client fixed-window limit for /api/* (0 = off).
    rate_limit_per_minute: int = field(default_factory=lambda: int(os.getenv("RATE_LIMIT_PER_MINUTE", "60")))
    # Behind Cloudflare the real client IP is in CF-Connecting-IP. Only trust it when the
    # EB security group admits Cloudflare ranges only (otherwise it can be spoofed).
    trust_cf_connecting_ip: bool = field(default_factory=lambda: _bool("TRUST_CF_CONNECTING_IP", _is_prod()))

    @property
    def is_production(self) -> bool:
        return self.app_env in ("production", "prod")


def _is_prod() -> bool:
    return (os.getenv("APP_ENV") or os.getenv("NODE_ENV") or "").lower() in ("production", "prod")


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def get_settings() -> Settings:
    return Settings()
