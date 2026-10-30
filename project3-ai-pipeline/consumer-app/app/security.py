"""Edge hardening for a publicly reachable consumer app (port 80 behind Cloudflare).

* client_ip()          - real client IP (CF-Connecting-IP only when explicitly trusted)
* RateLimiter          - fixed-window per-IP limiter for /api/* (in-memory, bounded)
* security_headers()   - CSP, anti-framing, nosniff, no-referrer, cache rules
"""
from __future__ import annotations

import time

from starlette.requests import Request

# Only same-origin resources: the UI bundle, fonts and API all come from this app.
# style-src needs 'unsafe-inline' for React's style={{...}} bars; no inline scripts allowed.
UI_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
          "font-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
          "frame-ancestors 'none'")


# The legacy /classic console is a single self-contained HTML file with inline JS/CSS.
CLASSIC_CSP = UI_CSP.replace("script-src 'self'", "script-src 'self' 'unsafe-inline'")


def client_ip(request: Request, trust_cf: bool) -> str:
    if trust_cf:
        cf = request.headers.get("cf-connecting-ip")
        if cf:
            return cf.strip()
    return request.client.host if request.client else "unknown"


class RateLimiter:
    def __init__(self, per_minute: int, max_clients: int = 10000) -> None:
        self.per_minute = per_minute
        self.max_clients = max_clients
        self._buckets: dict[str, tuple[int, int]] = {}  # ip -> (window, count)

    def allow(self, key: str, now: float | None = None) -> tuple[bool, int]:
        """Returns (allowed, seconds_until_reset)."""
        if self.per_minute <= 0:
            return True, 0
        now = time.time() if now is None else now
        window = int(now // 60)
        w, count = self._buckets.get(key, (window, 0))
        if w != window:
            w, count = window, 0
        count += 1
        if len(self._buckets) >= self.max_clients and key not in self._buckets:
            # Evict stale windows first; if still full, drop everything (memory cap beats precision).
            self._buckets = {k: v for k, v in self._buckets.items() if v[0] == window}
            if len(self._buckets) >= self.max_clients:
                self._buckets.clear()
        self._buckets[key] = (w, count)
        return count <= self.per_minute, int(60 - (now % 60)) + 1


def apply_security_headers(path: str, headers, docs_enabled: bool) -> None:
    headers.setdefault("X-Content-Type-Options", "nosniff")
    headers.setdefault("Referrer-Policy", "no-referrer")
    headers.setdefault("X-Frame-Options", "DENY")
    headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    is_docs = docs_enabled and (path.startswith("/docs") or path.startswith("/redoc") or path == "/openapi.json")
    if path == "/classic":
        headers.setdefault("Content-Security-Policy", CLASSIC_CSP)
    elif not is_docs:  # Swagger UI loads its JS from a CDN, so only the docs pages skip the strict CSP
        headers.setdefault("Content-Security-Policy", UI_CSP)
    if path.startswith("/api/") or path in ("/", "/index.html", "/classic"):
        headers.setdefault("Cache-Control", "no-store")
    elif path.startswith("/assets/"):
        headers.setdefault("Cache-Control", "public, max-age=31536000, immutable")  # hashed filenames
