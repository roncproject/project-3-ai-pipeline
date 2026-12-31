# multideplo – Project 3: AI Node Pipeline + System Desk dashboard (v1.1.0)

> **Full operations manual:** `docs/MANUAL.md` covers local install and testing on Windows 11, deployment and
> testing on AWS Elastic Beanstalk, Cloudflare setup (proxied DNS or Tunnel, WAF, Access) and troubleshooting.

Three containers on a private Docker network. The consumer app is the **only** public entry point and
serves the embedded React dashboard ("Project 3 System Desk").

| Container | What it does | Port | RAM limit |
|---|---|---|---|
| `llama-engine` | SmolLM2-360M-Instruct (Q4_K_M GGUF) on the official llama.cpp server | 8080, internal only | 400M |
| `laya-engine` | "Laya AI" System 1 decision engine: ModernBERT-base zero-shot, int8 ONNX | 8000, internal only | 550M |
| `ai-consumer-app` | FastAPI orchestrator **and** the embedded React dashboard. Every `/api/*` call needs `X-API-Key` | EB host **80** → 8088; laptop 127.0.0.1:8088 | 150M |

```
browser ──HTTPS──► Cloudflare WAF ──► EB :80 ──► ai-consumer-app ──┬─► laya-engine  /predict
                                                (React UI + API)   └─► llama-engine /v1/chat/completions
```

Model weights are **not** in Git. The engines download them from Hugging Face on first boot
(about 270 MB + 150 MB) and cache them in named Docker volumes.

---

## 1. Run it on Windows 11

### Prerequisites (one time)
1. **Docker Desktop for Windows** (WSL 2 backend, Compose 2.24 or newer): <https://www.docker.com/products/docker-desktop/>.
   Under *Settings → Resources*, give it at least **4 GB RAM** and 2 CPUs.
2. Start Docker Desktop and wait until it shows **Engine running**.
3. Unzip this package, e.g. to `C:\dev\multideplo`. Avoid OneDrive-synced folders.

Node.js is **not** needed on the laptop: the Docker build compiles the React dashboard.

### Start, test and stop (PowerShell or cmd, in the unzipped folder)
```powershell
.\p3.cmd mock      # quick run without model downloads (~1-2 min, first build a bit longer)
.\p3.cmd test      # 10 end-to-end checks, should print ALL CHECKS PASSED
.\p3.cmd down

.\p3.cmd up        # real stack: builds images, downloads models, waits until ready
.\p3.cmd test
.\p3.cmd open      # opens the dashboard at http://localhost:8088 and copies the key to the clipboard
.\p3.cmd token     # show and copy the local X-API-Key again
.\p3.cmd status    # containers, health, memory use vs. limits
.\p3.cmd logs      # follow logs (Ctrl+C to stop)
.\p3.cmd unittest  # Python + React unit tests in throw-away containers
.\p3.cmd down      # stop (the model cache is kept)
.\p3.cmd reset     # stop and delete the cached models
.\p3.cmd bundle    # build dist\multideplo-eb-bundle.zip for Elastic Beanstalk
.\p3.cmd test -BaseUrl https://ai.example.com -Key <token> -OriginHost <EB host>   # test the live site
```

**Admin token:** the first `up`, `mock` or `debug` writes a random `X_ADMIN_TOKEN` into `.env`. That file is
git-ignored and never part of the EB bundle. The laptop therefore runs with the same "key required" security
as production. In the dashboard, paste the key into **CACHED IDENTITY KEY**. By default it is remembered in
this browser; untick *remember on this device* to keep it in memory only.

The laptop publishes **127.0.0.1:8088** only, so nothing is visible on your network, and Swagger docs are
at <http://localhost:8088/docs>. The previous lightweight console is still available at `/classic`.

### Try the API by hand
```powershell
$key = (Select-String -Path .env -Pattern '^X_ADMIN_TOKEN=(.+)$').Matches[0].Groups[1].Value
$h = @{ "X-API-Key" = $key }
Invoke-RestMethod http://localhost:8088/api/status -Headers $h
Invoke-RestMethod -Method Post http://localhost:8088/api/process -Headers $h -ContentType 'application/json' `
  -Body '{"text":"Where can I see the Night Watch?","labels":["monument","sight","art","complaint"]}'
```

### Front-end development (optional, needs Node 22)
```powershell
cd project3-ai-pipeline\consumer-app\frontend
npm ci
npm test           # vitest + Testing Library
npm run dev        # http://localhost:5173, proxies /api to the running stack on :8088
npm run build      # writes ..\app\static\ui (served by FastAPI at /)
```

---

## 2. API (ai-consumer-app)

| Method & path | Auth | Purpose |
|---|---|---|
| `GET /` | – | React dashboard |
| `GET /classic` | – | Previous lightweight HTML console |
| `GET /health` | – | Liveness, always 200 while the process runs (Docker and EB health checks) |
| `GET /api/status` | key | Readiness of both engines, queue stats and config |
| `POST /api/process` `{text, labels?, generate?}` | key | Full pipeline. Returns `decision`, `route`, `generation`, plus the flat UI fields `confidence`, `classification`, `response` |
| `POST /api/classify` `{text, labels?, multi_label?}` | key | Laya only |
| `POST /api/generate` `{prompt, system?, max_tokens?, temperature?}` | key | SmolLM only |
| `POST /api/jobs`, `GET /api/jobs/{id}` | key | Async jobs |

Error codes: `401` bad or missing key · `429` rate limit (60/min per client IP by default) or queue full ·
`503` in production when no `X_ADMIN_TOKEN` is configured (fail closed).

**Production mode** (`NODE_ENV=production`, set in `docker-compose.yml`): the key is required, `/docs` and
`/openapi.json` are off, and the real client IP is read from Cloudflare's `CF-Connecting-IP` header for rate
limiting. Every response carries security headers (CSP `'self'` only, no framing, `nosniff`, `no-referrer`).

---

## 3. Deploy to AWS Elastic Beanstalk (Docker on Amazon Linux 2023)

1. **Port 80:** the spec maps host `80` to the consumer app. Only one container can own port 80. If
   RuhRohgue already publishes 80 on this instance, set `P3_PUBLIC_PORT` (e.g. 8088) and route to it, or put a
   reverse proxy in front. See the report.
2. **Environment properties** (EB console → Configuration → Updates, monitoring and logging): set
   `X_ADMIN_TOKEN` to a long random value. Optional: `P3_PUBLIC_PORT`, `PIPELINE_LABELS`,
   `RATE_LIMIT_PER_MINUTE`.
3. **Security group:** allow inbound 80 only from the Cloudflare IP ranges (the AWS managed prefix list).
   `TRUST_CF_CONNECTING_IP=true` relies on this.
4. Build the bundle with `.\p3.cmd bundle` and upload it (*Upload and deploy*, or `eb deploy`).
   EB builds the images on the instance, including a short Node build stage for the dashboard.
5. Use a root volume of at least 20 GB. On first deploy the engines take a few minutes to download the models.

---

## 4. Layout
```
multideplo/
├── docker-compose.yml          # production / EB (ports 80:8088, X_ADMIN_TOKEN, NODE_ENV=production)
├── docker-compose.local.yml    # laptop: 127.0.0.1:8088 only, docs on
├── docker-compose.mock.yml     # no-model mock mode
├── docker-compose.debug.yml    # also publish engines on localhost
├── p3.ps1 / p3.cmd             # Windows control script
├── .env.example  .gitignore  .gitattributes
├── docs/                       # reports + screenshots
├── ruhrohgue-deployment/       # Project 1 (untouched placeholder)
└── project3-ai-pipeline/
    ├── consumer-app/
    │   ├── frontend/           # React 19 + Vite dashboard (src/App.jsx, src/api.js, tests)
    │   ├── app/                # FastAPI: main.py, security.py, pipeline.py, engines.py, static/
    │   ├── tests/              # pytest (API, security, UI serving)
    │   └── Dockerfile          # multi-stage: node build -> python runtime
    ├── laya-engine/            # FastAPI + onnxruntime ModernBERT + tests
    ├── llama-engine/Dockerfile # official llama.cpp server + baked-in entrypoint
    └── scripts/entrypoint-llama.sh
```
