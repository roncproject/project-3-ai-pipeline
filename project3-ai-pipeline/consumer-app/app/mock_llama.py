"""Tiny stand-in for llama-server's OpenAI-compatible API.

Used only for tests and for the optional "mock" local mode (no model download).
Run: uvicorn app.mock_llama:app --port 8080
"""
from __future__ import annotations

import time

from fastapi import FastAPI

app = FastAPI(title="mock llama-server")


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/v1/chat/completions")
async def chat(body: dict):
    messages = body.get("messages", [])
    system = next((m["content"] for m in messages if m.get("role") == "system"), "")
    user = next((m["content"] for m in reversed(messages) if m.get("role") == "user"), "")
    route = system.split("classified as '")[1].split("'")[0] if "classified as '" in system else "n/a"
    text = f"[mock-llm] route={route}. You said: {user[:200]}"
    return {
        "id": "mock-1", "object": "chat.completion", "created": int(time.time()), "model": "mock-smollm",
        "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}],
        "usage": {"prompt_tokens": len(system.split()) + len(user.split()), "completion_tokens": len(text.split())},
    }
