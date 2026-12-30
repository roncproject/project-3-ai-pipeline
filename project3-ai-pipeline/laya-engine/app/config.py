"""Runtime configuration for the Laya engine (all values come from env vars)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


@dataclass(frozen=True)
class Settings:
    # "onnx" = real ModernBERT zero-shot model, "mock" = deterministic keyword scorer
    backend: str = field(default_factory=lambda: os.getenv("LAYA_BACKEND", "onnx").lower())
    model_repo: str = field(default_factory=lambda: os.getenv("LAYA_MODEL_REPO", "MoritzLaurer/ModernBERT-base-zeroshot-v2.0"))
    model_revision: str = field(default_factory=lambda: os.getenv("LAYA_MODEL_REVISION", "d421c4545a438fd006fb43f8b981c5d908faa1e1"))
    onnx_file: str = field(default_factory=lambda: os.getenv("LAYA_ONNX_FILE", "onnx/model_quantized.onnx"))
    model_dir: str = field(default_factory=lambda: os.getenv("LAYA_MODEL_DIR", "/models"))
    hf_endpoint: str = field(default_factory=lambda: os.getenv("HF_ENDPOINT", "https://huggingface.co").rstrip("/"))
    hf_endpoint_fallback: str | None = field(default_factory=lambda: os.getenv("HF_ENDPOINT_FALLBACK") or None)
    hf_token: str | None = field(default_factory=lambda: os.getenv("HF_TOKEN") or None)
    max_length: int = field(default_factory=lambda: int(os.getenv("LAYA_MAX_LENGTH", "512")))
    threads: int = field(default_factory=lambda: int(os.getenv("LAYA_THREADS", "1")))
    load_retry_seconds: float = field(default_factory=lambda: float(os.getenv("LAYA_LOAD_RETRY_SECONDS", "60")))
    max_labels: int = field(default_factory=lambda: int(os.getenv("LAYA_MAX_LABELS", "10")))
    max_text_chars: int = field(default_factory=lambda: int(os.getenv("LAYA_MAX_TEXT_CHARS", "4000")))
    default_labels: list[str] = field(default_factory=lambda: _csv(os.getenv(
        "LAYA_DEFAULT_LABELS", "question,complaint,request,feedback,other")))
    hypothesis_template: str = field(default_factory=lambda: os.getenv(
        "LAYA_HYPOTHESIS_TEMPLATE", "This text is about {}."))


def get_settings() -> Settings:
    return Settings()
