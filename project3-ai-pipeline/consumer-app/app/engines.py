"""HTTP clients for the two private AI engines."""
from __future__ import annotations

from urllib.parse import urlsplit

import httpx


class EngineError(RuntimeError):
    pass


def base_url(url: str) -> str:
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


class Engines:
    """Wraps both engines. Clients are injectable so tests can use in-process transports."""

    def __init__(self, laya_url: str, llama_url: str, timeout: float,
                 laya_client: httpx.AsyncClient | None = None,
                 llama_client: httpx.AsyncClient | None = None) -> None:
        self.laya_url = laya_url
        self.llama_url = llama_url
        t = httpx.Timeout(timeout, connect=5.0)
        # trust_env=False: internal calls must never go through a corporate HTTP(S)_PROXY
        self.laya = laya_client or httpx.AsyncClient(timeout=t, trust_env=False)
        self.llama = llama_client or httpx.AsyncClient(timeout=t, trust_env=False)

    async def aclose(self) -> None:
        await self.laya.aclose()
        await self.llama.aclose()

    async def classify(self, text: str, labels: list[str], multi_label: bool = False) -> dict:
        try:
            r = await self.laya.post(self.laya_url, json={"text": text, "labels": labels, "multi_label": multi_label})
        except httpx.HTTPError as exc:
            raise EngineError(f"laya-engine unreachable: {exc.__class__.__name__}: {exc}") from exc
        if r.status_code != 200:
            raise EngineError(f"laya-engine returned HTTP {r.status_code}: {r.text[:300]}")
        return r.json()

    async def chat(self, messages: list[dict], max_tokens: int, temperature: float) -> dict:
        payload = {"messages": messages, "max_tokens": max_tokens, "temperature": temperature, "stream": False}
        try:
            r = await self.llama.post(self.llama_url, json=payload)
        except httpx.HTTPError as exc:
            raise EngineError(f"llama-engine unreachable: {exc.__class__.__name__}: {exc}") from exc
        if r.status_code != 200:
            raise EngineError(f"llama-engine returned HTTP {r.status_code}: {r.text[:300]}")
        data = r.json()
        try:
            content = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise EngineError(f"unexpected llama-engine response: {str(data)[:300]}") from exc
        return {"text": (content or "").strip(), "usage": data.get("usage"), "model": data.get("model")}

    async def health(self) -> dict:
        out = {}
        for name, client, url in (("laya-engine", self.laya, self.laya_url), ("llama-engine", self.llama, self.llama_url)):
            try:
                r = await client.get(base_url(url) + "/health", timeout=5.0)
                body = r.json() if r.headers.get("content-type", "").startswith("application/json") else {}
                out[name] = {"ok": r.status_code == 200, "http": r.status_code,
                             "status": body.get("status", "ok" if r.status_code == 200 else "unavailable")}
            except Exception as exc:  # noqa: BLE001
                out[name] = {"ok": False, "status": "unreachable", "error": exc.__class__.__name__}
        return out
