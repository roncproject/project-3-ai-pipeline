# Project 3 – System Desk Dashboard (UI spec v1.1.0): Build Report

*Prepared for ron.c.project · 28 September 2026 · Deliverable: `multideplo-project3-v1.1.zip`*

## 1. Summary

I built the embedded React dashboard from **ai-consumer-app-design v1.1.0** into the existing `ai-consumer-app`
from `multideplo-project3.zip`. It talks to the same two private engines (Laya / ModernBERT and SmolLM2) through
the consumer's `/api/process` endpoint. Because the spec makes the consumer app the public front door on port 80,
I also hardened it for internet exposure.

| Area | What was built |
|---|---|
| **React dashboard** | React 19 + Vite, following the spec's layout and terminal look (black and green, IBM Plex Mono). It includes the cached identity key field, a text prompt, candidate labels (default `monument, sight, art, complaint`), the dual-engine run button, the System 1 panel (route, confidence, a probability bar per label, raw JSON) and the System 2 panel (SmolLM reply, real latency figures). Additions: a live engine status bar, cancel, Ctrl+Enter to run, input and label limits, a "remember key" toggle, and a mobile layout. |
| **Build and serving** | A multi-stage Dockerfile: Node builds the UI, and only the static files are copied into the small Python image. FastAPI serves it at `/`, with hashed assets under `/assets`. No Node runtime ships and nothing loads from external CDNs; the font is self-hosted. |
| **API compatibility** | `/api/process` now also returns the flat fields the spec's UI code reads (`confidence`, `classification`, `response`) alongside the existing ones, so older clients keep working. |
| **Public-port hardening** | The API fails closed when no admin token is set. It adds per-IP rate limiting (Cloudflare-aware), strict security headers (CSP `'self'`, no framing, `nosniff`, `no-referrer`), turns off Swagger in production, and logs rejected keys with the client IP. |
| **Deployment config** | `ports: "${P3_PUBLIC_PORT:-80}:8088"`, `API_KEY=${X_ADMIN_TOKEN}`, and `NODE_ENV=production`, as in the spec. The laptop override publishes 127.0.0.1:8088 only, with the same key requirement. |
| **Windows tooling** | `p3 up`, `mock` and `debug` create a random local admin token in `.env`. `p3 token` and `p3 open` copy it to the clipboard. `p3 test` now has 10 checks, including the UI, security headers and key enforcement. `p3 unittest` also runs the React tests. |
| **Tests** | 41 automated tests: 21 consumer (10 new for UI serving and security), 10 Laya and 10 React (vitest + Testing Library), plus the 10-check PowerShell smoke test. |

![The dashboard after a full run (mock engines)](dashboard-screenshot.png)

## 2. What I verified, and what I could not

| Verified ✅ | Not verified here ⚠️ |
|---|---|
| All 41 unit tests pass. A clean `npm ci` from the lock file, the tests and the production build all work (the same steps the Docker stage runs). | `docker build` / `docker compose up` (no Docker daemon in my environment) |
| A **real browser** (headless Chromium) against a live stack in production mode: locked status without a key, the 401 security alert, a full run showing route, confidence, bars and reply, the key persisting after reload, the self-hosted font loading, no sideways scrolling on mobile, and **zero CSP violations** | The real SmolLM and ModernBERT models (their Hugging Face downloads are blocked here). The mock Laya scorer produced the scores in the screenshots. |
| `p3 test` (10/10) under PowerShell 7 against that stack. Token generation and `.env` handling, including Windows line endings and no BOM, are read correctly by Compose. | Windows PowerShell 5.1 on a real Windows 11 laptop |
| The lock file contains the Alpine (musl) native build binaries for both x64 and ARM64 | Deployment on EB, Cloudflare behaviour |

**Recommended first run:** `p3 mock` → `p3 test` → `p3 open` (paste the key) → `p3 down` → `p3 up` → `p3 test`.

## 3. Problems found in the UI spec, and how I resolved them

1. **The JSX can't run as a static file.** `static/app.js` uses JSX and `import … from 'react'`, which
   browsers can't execute directly. I added a Vite build: a `frontend/` workspace compiled in a Docker build
   stage. Your laptop and the EB instance don't need Node installed.
2. **The UI reads fields the API doesn't return.** The spec reads `pipelineOutput.confidence`,
   `.classification` and `.response`; the API returns `decision.confidence`, `decision` and `generation.text`.
   I fixed this on both sides: the API now also returns those flat fields, and the UI normalises either shape.
3. **Crashes and NaN on partial results.** `(confidence * 100).toFixed(2)` shows "NaN%" when Laya is down,
   and `response.json()` throws on non-JSON replies (a Cloudflare challenge page, a 502). The UI now shows
   "n/a", lists pipeline warnings, and turns every HTTP status into a clear message (401/403 security alert,
   429 rate limit, 503, WAF/HTML responses).
4. **An empty token would make the API public.** With `API_KEY=${X_ADMIN_TOKEN}`, a missing EB property gives
   an empty `API_KEY`. The app previously treated that as auth off, so the API would have been **open on
   port 80**. Now, in production an empty key makes `/api/*` answer 503, and the log says why. `/health` stays
   open so EB and Docker health checks don't fail.
5. **Port 80 conflict.** Only one container can publish host port 80. If RuhRohgue already serves port 80 on
   the same instance, `docker compose up` fails and takes the deployment down with it. The mapping is now
   `${P3_PUBLIC_PORT:-80}:8088` (the spec default, but changeable). See Questions.
6. **`NODE_ENV=production` does nothing in a Python container.** I kept it as the spec asks and made the app
   honour it as its production switch (`APP_ENV` is also accepted).
7. **The key in `localStorage`.** Any script injection could read it. Mitigations: a strict CSP (only the
   app's own scripts, no inline scripts, no third-party code), and a "remember on this device" toggle; when it
   is off, the key is held in memory only. The status bar waits until you stop typing before re-checking
   the key, so typing doesn't fire an API call per character.
8. **Small fixes:** the "AI PIPELINE PIPELINE CONTROL" title typo, the placeholder latency text (real
   decision, generation and total timings are shown now), and the empty section 4 "Integration & Deployment
   Instructions" (written in README §3 and below).
9. **Labels:** the spec's `monument, sight, art, complaint` are now the server defaults too, with a
   SmolLM instruction for each route. The earlier generic labels are kept as fallbacks.

## 4. Design decisions

### 4.1 Front end
- **React 19 + Vite**, with no UI framework, to keep the bundle small (about 72 KB gzipped JS) and the look
  matching the spec. Styling moved from inline style objects to one CSS file so the strict CSP stays clean
  and the layout can adapt to mobile.
- A thin, fully tested `api.js` layer (key storage, label parsing, error mapping, response normalisation)
  keeps `App.jsx` simple.
- The engine status bar polls `/api/status` every 15 s, which is well inside the rate limit.
- The previous lightweight console remains at `/classic` (it has classify-only and async-job buttons), useful
  for operators.

### 4.2 Security layers (outermost first)

| Layer | Owner | Protects against |
|---|---|---|
| Cloudflare WAF, "I'm Under Attack", token rule | Cloudflare (your config) | Scanners, bots, DDoS |
| EB security group allowing Cloudflare IP ranges only | AWS (your config) | Bypassing Cloudflare via the EB URL or IP |
| `X-API-Key` on every `/api/*` call, constant-time compare, fail closed | ai-consumer-app | Unauthorised use of the AI engines |
| Per-IP rate limit, 60/min (`CF-Connecting-IP` when trusted) | ai-consumer-app | Brute-forcing the key, CPU exhaustion |
| CSP, `X-Frame-Options`, `nosniff`, `no-referrer`, no `/docs` in production, no `Server` header | ai-consumer-app | XSS key theft, clickjacking, fingerprinting |
| Engines on the private `p3-ai-net`, no host ports | Docker | Direct access to the models |

### 4.3 Local testing on Windows 11
The laptop runs **production security** (`NODE_ENV=production`, key required), so what you test is what you
deploy. Only the port binding (127.0.0.1:8088), Swagger and Cloudflare IP trust differ. The random local token
lives in a git-ignored `.env` that is never included in the EB bundle; if the bundle contained a `.env`, EB
would silently stop generating its own.

## 5. Suggestions

1. **Encrypt the Cloudflare → origin leg (important).** With the origin on plain port 80, Cloudflare runs in
   "Flexible" mode: traffic, **including the `X-API-Key` header**, crosses the internet unencrypted between
   Cloudflare and AWS. Note that "tunnels through AWS managed prefix lists" in the diagram is really IP
   allow-listing, not a tunnel. Two options: a real **Cloudflare Tunnel** (`cloudflared` container, no inbound
   ports at all), or a Cloudflare Origin Certificate on 443 with SSL mode **Full (strict)**.
2. **Consider Cloudflare Access (Zero Trust)** in front of the dashboard: SSO/e-mail login per person instead
   of one shared admin token that everyone pastes into a browser. The API key can stay as defence in depth.
3. **Rotate `X_ADMIN_TOKEN`** periodically and use at least 32 random characters (the app warns below 24).
4. **Build images in CI** (GitHub Actions → ECR/GHCR) and let EB pull them, rather than building Node and
   Python stages on the t3.medium where Project 1 is running.
5. **Tune the label phrasing** once the real model runs. "monument" and "sight" overlap; a hypothesis template
   such as "This question is about a {}." or more distinct labels (e.g. "historic building", "viewpoint")
   usually separate better with zero-shot NLI.
6. **Add a history panel** (last N runs, kept in memory) and optional async-job mode in the dashboard if
   operators will compare many prompts.

## 6. Questions for you

1. **Who owns port 80 on the instance today?** If RuhRohgue already publishes 80, should the dashboard go on
   another port with its own Cloudflare route, a subdomain behind a small reverse proxy (e.g.
   `ai.ruhrohgue.dev`), or a path such as `ruhrohgue.dev/ai/`?
2. **What exactly does the Cloudflare "Token Match" rule check?** If it requires a header on *every* request,
   the browser's first page load (`GET /`, which carries no custom header) will be blocked. Should the rule
   apply to `/api/*` only (then it can match the same `X-API-Key`), or rely on a cookie, or Cloudflare Access?
3. **Who uses the dashboard?** One shared admin token, or several people who each need their own access?
4. **Are `monument, sight, art, complaint` the final categories?** And should a route do more than change
   the SmolLM instruction, for example forwarding complaints somewhere or storing results?
5. **Should the async job queue and "classify only" be visible in the new dashboard,** or is the single
   dual-engine button (as in the spec) the intended scope?
6. **Can you share the current RuhRohgue service definition** (ports, memory) so I can deliver a fully merged
   `docker-compose.yml` and remove the port-80 uncertainty?

## 7. Sources
- UI spec: `ai-consumer-app-design.txt` v1.1.0 · pipeline spec: `project3_ai_pipeline_design.md` · previous build: `multideplo-project3.zip`, `Project3-Build-Report.pdf` (archived in `docs/v1.0-pipeline/`)
- EB Docker Compose `.env` behaviour: docs.aws.amazon.com/elasticbeanstalk/latest/dg/create_deploy_docker.container.console.html
