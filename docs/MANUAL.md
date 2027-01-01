# Project 3 AI Pipeline & System Desk — Operations Manual

*Version 1.1 · 28 September 2026 · applies to package `multideplo-project3-v1.1` (and later builds of it)*

This manual covers everything needed to run the Project 3 AI pipeline and its System Desk dashboard:

- **Part A** – install, run and test it locally on a Windows 11 PC
- **Part B** – install, run and test it remotely on AWS Elastic Beanstalk (EB)
- **Part C** – put it behind Cloudflare (DNS, TLS, WAF, "I'm Under Attack", token match, Tunnel, Access)
- **Part D** – reference: settings, commands, error codes, go-live checklist

> **Note — what has and has not been tested.** Every command and check in Part A was tested against the code
> (unit tests, a live local stack, a real browser, and the PowerShell scripts under PowerShell 7). The
> AWS and Cloudflare procedures in Parts B and C follow the vendors' current documentation, but I could not run them against a real
> account. Cloudflare and AWS rename console menus from time to time. If a menu name differs, use the
> console's search box with the setting name given here.

Placeholders used throughout:

| Placeholder | Meaning | Example |
|---|---|---|
| `<TOKEN>` | the admin token (`X_ADMIN_TOKEN`), sent as the `X-API-Key` header | 64 hex characters |
| `ai.ruhrohgue.dev` | the public hostname for the dashboard; choose your own | `ai.ruhrohgue.dev` |
| `<eb-env>` | your EB environment name | `multideplo-prod` |
| `<eb-cname>` | your EB environment URL | `multideplo-prod.eba-xxxx.eu-central-1.elasticbeanstalk.com` |
| `<region>` | your AWS region | `eu-central-1` |

---

## 1. What you are installing

```
 Browser ──HTTPS──► Cloudflare (DNS, TLS, WAF, challenge, token match)
                        │
          Path 1: proxied DNS → EB instance :80        Path 2: Cloudflare Tunnel (outbound only)
                        │                                   │
                        ▼                                   ▼
               ┌───────────────────── EB instance (t3.medium) ─────────────────────┐
               │  ai-consumer-app  (FastAPI + React dashboard, port 8088)           │
               │        │  private network p3-ai-net                                │
               │        ├──► laya-engine   ModernBERT zero-shot (System 1)  :8000   │
               │        └──► llama-engine  SmolLM2-360M (System 2)          :8080   │
               │  RuhRohgue (Project 1) runs alongside, untouched                   │
               └────────────────────────────────────────────────────────────────────┘
```

| Container | Role | Reachable from | RAM limit |
|---|---|---|---|
| `ai-consumer-app` | Serves the dashboard at `/` and the API at `/api/*`. The only entry point | host port (EB: 80, laptop: 127.0.0.1:8088) or the Tunnel | 150 MB |
| `laya-engine` | Classifies the text against candidate labels (probability per label) | only `ai-consumer-app` | 550 MB |
| `llama-engine` | Generates the reply (OpenAI-compatible chat API) | only `ai-consumer-app` | 400 MB |
| `p3-cloudflared` (optional) | Cloudflare Tunnel connector, started only with the `tunnel` profile | outbound only | 96 MB |

**How a request flows:** the dashboard POSTs `{text, labels, generate}` to `/api/process` with the header
`X-API-Key`. The consumer asks Laya which label fits best. If confidence is at least 0.45, that label becomes the
route; otherwise the route is `uncertain`. SmolLM then writes a reply using a route-specific instruction.
The answer contains the route, confidence, all label scores, the reply and timings.

**Model weights** are not in the package. On first start the engines download them from Hugging Face
(SmolLM2 ≈ 105 MB, ModernBERT ≈ 151 MB) into Docker volumes. Later starts reuse them.

---

# Part A — Local installation on Windows 11

## A1. Requirements

| Item | Minimum | Recommended |
|---|---|---|
| Windows | Windows 11 22H2, 64-bit, Home or Pro | latest updates |
| CPU | 4 threads, virtualization enabled in BIOS/UEFI | 8 threads |
| RAM | 8 GB | 16 GB |
| Free disk | 10 GB | 20 GB |
| Internet | needed for the first build and the model download | — |
| Admin rights | needed once, to install WSL 2 and Docker Desktop | — |

You do **not** need Python, Node.js or Git: everything is built inside Docker.

> **Note:** Docker Desktop is free for personal use, education and small businesses (fewer than 250 employees
> *and* under USD 10 million annual revenue). Larger organisations need a paid subscription.

## A2. Install WSL 2

1. Right-click **Start → Terminal (Admin)**.
2. Run:
   ```powershell
   wsl --install
   ```
3. Restart the PC when asked.
4. After the restart, open a normal terminal and run:
   ```powershell
   wsl --update
   wsl --status
   ```
   `Default Version: 2` must be shown.

If `wsl --install` reports that virtualization is disabled, enable **Intel VT-x / AMD-V (SVM)** in the
BIOS/UEFI setup and repeat.

## A3. Install Docker Desktop

1. Install it with winget (or download it from <https://www.docker.com/products/docker-desktop/>):
   ```powershell
   winget install -e --id Docker.DockerDesktop
   ```
2. Start **Docker Desktop**, accept the licence, and keep **Use WSL 2 based engine** switched on
   (*Settings → General*).
3. Wait until the bottom-left corner shows **Engine running**.
4. Give WSL enough memory. Create the file `%UserProfile%\.wslconfig` (for example with
   `notepad $env:USERPROFILE\.wslconfig`) containing:
   ```ini
   [wsl2]
   memory=6GB
   processors=4
   ```
   Then run `wsl --shutdown` and restart Docker Desktop. 6 GB leaves room for the three containers
   (about 1.1 GB) plus the image builds.
5. Verify in a new terminal:
   ```powershell
   docker version
   docker compose version     # must be 2.24 or newer
   docker run --rm hello-world
   ```

## A4. Unpack the package

1. Download `multideplo-project3-v1.1.zip`.
2. Extract it to a short path **outside OneDrive**, e.g. `C:\dev\`, which gives `C:\dev\multideplo`.
3. Optional: remove the "downloaded from the internet" mark from all files:
   ```powershell
   cd C:\dev\multideplo
   Get-ChildItem -Recurse | Unblock-File
   ```
4. All commands below are run **in this folder**, in PowerShell or Command Prompt.

> **Note:** `p3.cmd` runs the control script `p3.ps1` with a one-off `-ExecutionPolicy Bypass`, so you do not
> have to change your PowerShell execution policy.

## A5. Configure (optional)

The defaults work without any configuration. To change something, copy the example file and edit it:

```powershell
Copy-Item .env.example .env
notepad .env
```

Relevant local settings: `PIPELINE_LABELS`, `CONFIDENCE_THRESHOLD`, `LLM_MAX_TOKENS`, `LLAMA_THREADS`
(see D1 for all settings). Do **not** put `P3_PUBLIC_PORT` or `P3_BIND_ADDR` values here expecting them to
change the laptop port; the laptop always uses `127.0.0.1:8088` (see A11 to change it).

**The admin token.** The first `up`, `mock` or `debug` command generates a random token and appends it to
`.env` as `X_ADMIN_TOKEN=local-…`. `.env` is git-ignored and never included in the EB bundle. To use your own
value, put `X_ADMIN_TOKEN=<your token>` in `.env` before the first start.

## A6. First run in mock mode (no model download)

Mock mode replaces both AI models with small stand-ins. It starts in 1–3 minutes (the very first build takes
longer) and proves that Docker, networking, security and the dashboard work.

```powershell
.\p3.cmd mock
```

Expected output (abridged):

```
  [OK]   Created a local admin token in .env  ->  show it any time with: .\p3.cmd token
==> Starting MOCK stack (no models)
 ✔ Container llama-engine      Started
 ✔ Container laya-engine       Started
 ✔ Container ai-consumer-app   Started
==> Waiting for engines ...
  21:40:12  laya-engine=ready  llama-engine=ok
  [OK]   All engines ready.

Dashboard: http://localhost:8088   (key: .\p3.cmd token)
```

Run the automated test:

```powershell
.\p3.cmd test
```

All 10 checks must show `[OK]`, followed by `ALL CHECKS PASSED`.

## A7. Use the dashboard

1. Run `.\p3.cmd open`. This copies the token to the clipboard and opens <http://localhost:8088>.
2. Paste the token into **CACHED IDENTITY KEY**. After a moment the **ENGINE LINK** line shows
   `laya-engine: ready` and `llama-engine: ok` in green.
   - *remember on this device* (ticked by default) stores the key in this browser. Untick it to keep the key in
     memory only; you will then need to paste it again after a page reload.
3. Type a question in **TEXT INPUT PROMPT**, e.g. `Where can I see the Night Watch by Rembrandt?`
4. Adjust **CANDIDATE LABELS** if you like (comma separated, at most 10). Default: `monument, sight, art, complaint`.
5. Click **🚀 EXECUTE DUAL-ENGINE ROUTING** (or press Ctrl+Enter).
6. Read the result:
   - **System 1 (Laya AI):** the route decision, its confidence, a bar per label and the raw classification.
   - **System 2 (SmolLM2):** the generated reply, any warnings, and the decision/generation/total latency.

In mock mode the reply starts with `[mock-llm]`, and the scores come from a keyword matcher, not the real model.

The previous minimal console (with "classify only" and async-job buttons) is still available at
<http://localhost:8088/classic>. Interactive API documentation is at <http://localhost:8088/docs>.

## A8. Run with the real AI models

```powershell
.\p3.cmd down
.\p3.cmd up
```

On the first `up`:

1. Docker builds the three images (5–15 minutes, depending on your connection and CPU).
2. The engines download their weights (about 260 MB). The script prints the status every 10 seconds, e.g.
   `laya-engine=downloading  llama-engine=unavailable`, then `laya-engine=ready  llama-engine=ok`.
3. The script waits up to 15 minutes. If it gives up, the download may still be running; check with
   `.\p3.cmd logs` and then `.\p3.cmd wait`.

Then:

```powershell
.\p3.cmd test
.\p3.cmd status     # memory per container vs. its limit
.\p3.cmd open
```

Later starts take seconds, because images and weights are cached.

> **Note:** the reply model is SmolLM2-360M (Q4_K_M), which fits the 400 MB limit with room to spare (about 300 MB in use).
> It is still a small model: keep prompts short and do not rely on it for facts. On a laptop expect roughly 70 ms for the decision
> and 0.3-3 s for the reply (see *Measured performance* below). To go back to the smaller SmolLM2-135M (about 105 MB download, about 120 MB
> in use, noticeably less accurate), set `LLAMA_MODEL_FILE=SmolLM2-135M-Instruct-Q4_K_M.gguf` and `LLAMA_MODEL_URL` to the 135M file.

## A9. Test locally

### A9.1 Automated smoke test — `.\p3.cmd test`

| Check | What it proves |
|---|---|
| liveness /health | the consumer app is running |
| engines ready | both engines are loaded and reachable over the private network |
| auth enforced | `/api/*` answers 401 without a key and with a wrong key |
| react dashboard | `/` serves the dashboard with its security headers, and the JavaScript bundle loads |
| classify | Laya returns a label and probabilities |
| generate | SmolLM returns text |
| full pipeline | `/api/process` returns route, confidence and reply (the fields the dashboard shows) |
| async job | the job queue accepts, processes and returns a job |
| input validation | empty input is rejected with 422 |
| engines private | ports 8080 and 8000 are **not** reachable from Windows |

The script exits with code 0 when everything passes, so it can also be used in scripts.

### A9.2 Unit tests — `.\p3.cmd unittest`

This runs 43 tests in throw-away containers: 22 for the consumer API, security and job queue, 11 for Laya and 10 for the
React dashboard. Nothing is installed on Windows; the dashboard tests copy the source into the container, so
`node_modules` never appears in your folder.

> **Why containers, and not plain `pytest` on Windows?** The dependencies (`pydantic-core`, `onnxruntime`) ship
> prebuilt wheels only for the Python versions the images use (3.12). On a much newer Python, such as 3.15, `pip`
> tries to compile them and fails. So run the tests through `.\p3.cmd unittest`. To run them by hand, use a
> Python 3.12 container: `docker run --rm -v "${PWD}/project3-ai-pipeline/laya-engine:/srv" -w /srv python:3.12-slim sh -c "pip install -q -r requirements-dev.txt && python -m pytest -q tests"`
> (swap `laya-engine` for `consumer-app` for the other one). The test dependencies are in each engine's `requirements-dev.txt`.

### A9.3 Manual test cases (dashboard)

| # | Action | Expected result |
|---|---|---|
| 1 | Open the dashboard with an empty key field | ENGINE LINK: "locked. Enter a valid X-API-Key." |
| 2 | Type a prompt, leave the key empty, run | red alert: "Security Alert: Request blocked due to invalid or missing X-API-Key header." |
| 3 | Enter a wrong key, run | same alert |
| 4 | Enter the correct key | ENGINE LINK turns green within a second |
| 5 | Run with the default labels | both panels filled; route is one of the labels or `uncertain` |
| 6 | Enter 11 labels | button disabled, "(max 10)" shown in red |
| 7 | Empty prompt | button disabled |
| 8 | Reload the page with *remember* ticked | the key is still there |
| 9 | Untick *remember*, reload | the key is gone |
| 10 | In a terminal: `docker stop llama-engine`, then run | System 1 filled, System 2 "No text generation returned." plus a warning "llama-engine unreachable"; status `partial`. Afterwards run `docker start llama-engine` |
| 11 | `docker stop laya-engine`, then run | route `unclassified`, confidence n/a, reply still generated. Afterwards run `docker start laya-engine` |
| 12 | Narrow the browser window to phone width | the panels stack vertically, with no sideways scrolling |

### A9.4 Manual API tests (PowerShell)

```powershell
$key = (Select-String -Path .env -Pattern '^X_ADMIN_TOKEN=(.+)$').Matches[0].Groups[1].Value
$h   = @{ "X-API-Key" = $key }

# health (no key needed)
Invoke-RestMethod http://localhost:8088/health

# engine status
Invoke-RestMethod http://localhost:8088/api/status -Headers $h | ConvertTo-Json -Depth 5

# full pipeline
$body = @{ text = "Is the Rijksmuseum open on Monday?"; labels = @("monument","sight","art","complaint"); generate = $true } | ConvertTo-Json
Invoke-RestMethod -Method Post http://localhost:8088/api/process -Headers $h -ContentType "application/json" -Body $body |
  Select-Object route, confidence, response, status

# must fail with 401
Invoke-RestMethod http://localhost:8088/api/status
```

The same with `curl.exe` (included in Windows 11; type `curl.exe`, because `curl` alone is a PowerShell alias).
The JSON body goes in a file, which avoids PowerShell's quoting differences between versions:

```powershell
curl.exe -s -H "X-API-Key: $key" http://localhost:8088/api/status
'{"text":"Where is the Van Gogh Museum?","labels":["monument","sight","art"]}' | Set-Content -Encoding ascii body.json
curl.exe -s -H "X-API-Key: $key" -H "Content-Type: application/json" --data-binary "@body.json" http://localhost:8088/api/process
```

## A10. Day-to-day commands

| Command | Purpose |
|---|---|
| `.\p3.cmd up` | build (if the code changed) and start the real stack |
| `.\p3.cmd mock` | start the mock stack |
| `.\p3.cmd debug` | real stack, and also publish the engines on `localhost:18080` (llama) and `localhost:18000/docs` (Laya) |
| `.\p3.cmd status` | containers, health, memory/CPU |
| `.\p3.cmd logs` | follow all logs (Ctrl+C stops following, not the stack) |
| `.\p3.cmd token` | show the key and copy it to the clipboard |
| `.\p3.cmd open` | copy the key and open the dashboard |
| `.\p3.cmd wait` | wait until the engines are ready |
| `.\p3.cmd test` | smoke test (A9.1) |
| `.\p3.cmd unittest` | unit tests (A9.2) |
| `.\p3.cmd down` | stop and remove containers (keeps images and models) |
| `.\p3.cmd reset` | also delete the downloaded models |
| `.\p3.cmd bundle` | create `dist\multideplo-eb-bundle.zip` for EB (Part B) |

Restart one container: `docker restart laya-engine`. Follow one log: `docker logs -f llama-engine`.

**Uninstall:** `.\p3.cmd reset`, then `docker image rm project3/ai-consumer-app project3/laya-engine project3/llama-engine project3/llama-engine-mock`,
then delete the folder.

## A11. Local troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| "Docker Desktop is not running" | the engine isn't started | start Docker Desktop and wait for *Engine running* |
| "Compose … 2.24+ is recommended" / `!override` error | Docker Desktop too old | update Docker Desktop |
| `ports are not available` / `bind: An attempt was made to access a socket…` on 8088 | port in use, or reserved by Windows (Hyper-V/WinNAT) | `netstat -ano \| findstr :8088` and `netsh interface ipv4 show excludedportrange protocol=tcp`. Change the port in `docker-compose.local.yml` (e.g. `127.0.0.1:18088:8088`) and test with `.\p3.cmd test -BaseUrl http://localhost:18088` |
| Engines stay `downloading` / `unavailable` | download blocked (proxy, firewall) or slow | `docker logs laya-engine` / `docker logs llama-engine`. Behind a company proxy, set it in Docker Desktop → *Settings → Resources → Proxies* |
| `wait` prints "rejected the local token (401)" | the container still has an old token | `.\p3.cmd up` (recreates the container with the token from `.env`) |
| `wait` prints "no API key configured (503)" | `X_ADMIN_TOKEN` is missing or empty in `.env` | delete the empty line and run `.\p3.cmd up` again (a new token is generated) |
| Container restarts; `docker inspect -f '{{.State.OOMKilled}}' laya-engine` prints `true` | memory limit hit | give WSL more memory (A3 step 4). Keep `LAYA_MAX_LENGTH` at 512 or lower |
| Dashboard shows "React dashboard not built" | you started the Python app outside Docker | use `.\p3.cmd up`; the Docker build compiles the UI |
| Dashboard alert "Rate limit reached" | more than 60 API calls per minute from your PC | wait one minute |
| `p3.cmd` does nothing / "running scripts is disabled" | you ran `p3.ps1` directly | use `p3.cmd`, or `powershell -ExecutionPolicy Bypass -File .\p3.ps1 <command>` |

---

# Part B — Remote installation on AWS Elastic Beanstalk

## B1. Prerequisites

- **AWS:** an account and an IAM user or role allowed to manage Elastic Beanstalk, EC2 (security groups and prefix
  lists), IAM (attach a policy to the instance role) and, optionally, ECR.
- **The existing environment:** the multideplo EB environment running RuhRohgue (Project 1). The platform must be
  **Docker running on 64bit Amazon Linux 2023** (Compose based), on a **t3.medium** (2 vCPU, 4 GB).
- **On your PC:**
  ```powershell
  winget install -e --id Amazon.AWSCLI              # AWS CLI v2
  winget install -e --id Amazon.SessionManagerPlugin # optional: shell access to the instance from the CLI
  winget install -e --id Python.Python.3.12          # only for the EB CLI
  pip install --user awsebcli                         # optional: EB CLI ('eb' command)
  aws configure                                       # access key, secret, <region>, output json
  ```
  The EB CLI is optional; everything can also be done in the EB console.
- **Cloudflare:** the zone `ruhrohgue.dev` active on Cloudflare (Part C).

## B2. Choose how the dashboard is exposed (decide first)

Only one container on the instance can own host port 80. Choose one path:

| | Path 1 — spec: port 80 + proxied DNS | Path 1b — port 8088 + Origin Rule | **Path 2 — Cloudflare Tunnel (recommended)** |
|---|---|---|---|
| When | RuhRohgue does **not** publish host port 80 | RuhRohgue already owns port 80 | always possible |
| Host port | `80:8088` | `8088:8088` | none public (`127.0.0.1:8088` for on-instance checks only) |
| Cloudflare → origin | plain HTTP over the internet (SSL mode "Flexible" for this hostname) | plain HTTP to port 8088 | encrypted tunnel, outbound from the instance |
| Security group | port 80 open **only** to Cloudflare IP ranges | port 8088 open only to Cloudflare | no inbound rule needed for Project 3 |
| Extra memory | — | — | ≈ 30–60 MB for the connector |
| EB properties | `P3_PUBLIC_PORT=80` (default) | `P3_PUBLIC_PORT=8088` | `COMPOSE_PROFILES=tunnel`, `CF_TUNNEL_TOKEN`, `P3_BIND_ADDR=127.0.0.1`, `P3_PUBLIC_PORT=8088` |

> **Warning — Path 1 and 1b send the `X-API-Key` unencrypted between Cloudflare and AWS.** The spec's
> diagram mentions "tunnels through AWS Managed Prefix Lists". A prefix list is only an IP allow-list; it does not
> encrypt anything. AWS also offers no managed prefix list for Cloudflare; you create your own (C2.4). Use
> Path 2 unless you have a reason not to.

To check whether RuhRohgue owns port 80, look for `ports:` under the `ruhrohgue` service in your current
`docker-compose.yml`, or on the instance run `sudo ss -tlnp | grep ':80 '` (B6).

## B3. Merge Project 3 into the multideplo repository

1. Copy the folder `project3-ai-pipeline\` from the package into your multideplo repository.
2. Open your repository's `docker-compose.yml` next to the package's `docker-compose.yml` and copy over:
   - the `x-logging` block at the top,
   - the services `llama-engine`, `laya-engine`, `ai-consumer-app` and `cloudflared`,
   - the networks `p3-ai-net` and `p3-edge`,
   - the volumes `p3-llama-models` and `p3-laya-models`.

   Leave the `ruhrohgue` service exactly as it is. Don't copy the local, mock or debug override files into the
   EB deployment; EB only reads `docker-compose.yml`.
3. Merge `.gitignore` and `.gitattributes` from the package (they keep `.env`, models, `node_modules` and
   build output out of Git, and keep shell scripts in LF line endings).
4. Make sure **no `.env` file is committed or bundled**. If the bundle contains a `.env`, EB stops generating
   its own, and your EB environment properties (including `X_ADMIN_TOKEN`) are silently ignored.
5. Validate on your PC:
   ```powershell
   docker compose config -q      # no output means valid
   docker compose config --services
   ```
6. Commit.

## B4. Prepare the EB environment

**1 · Generate the production token** (in PowerShell; keep it in a password manager):
```powershell
$b = New-Object byte[] 32; [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
($b | ForEach-Object { $_.ToString("x2") }) -join ""
```

**2 · Set the environment properties.** In the EB console: *Environments → `<eb-env>` → Configuration →
Updates, monitoring, and logging → Edit → Runtime environment variables → Add environment variable*
(plain text). Or use the EB CLI: `eb setenv NAME=value …`.

| Name | Path 1 | Path 1b | Path 2 |
|---|---|---|---|
| `X_ADMIN_TOKEN` | `<TOKEN>` | `<TOKEN>` | `<TOKEN>` |
| `P3_PUBLIC_PORT` | *(omit: 80)* | `8088` | `8088` |
| `P3_BIND_ADDR` | *(omit)* | *(omit)* | `127.0.0.1` |
| `COMPOSE_PROFILES` | *(omit)* | *(omit)* | `tunnel` |
| `CF_TUNNEL_TOKEN` | *(omit)* | *(omit)* | token from C3 step 1 |
| `TRUST_CF_CONNECTING_IP` | `true` (default, needs C2.4) | `true` (needs C2.4) | `true` (default) |

Optional: `PIPELINE_LABELS`, `CONFIDENCE_THRESHOLD`, `RATE_LIMIT_PER_MINUTE`, `LLM_MAX_TOKENS`, `LLAMA_THREADS` (D1).
EB limits all properties together to 4,096 bytes, which is plenty. Saving the properties restarts the
application.

**3 · Root volume.** *Configuration → Instance traffic and scaling → Edit → Root volume*: type **gp3**, size **20 GB** or
more (images ≈ 1.5 GB, models ≈ 260 MB, build cache and logs).

**4 · Shell access to the instance (recommended).** In *IAM → Roles → `aws-elasticbeanstalk-ec2-role` (or your
instance profile) → Add permissions*, attach **AmazonSSMManagedInstanceCore**. Session Manager then works with
no SSH key and no open port 22.

**5 · Deployment timeout.** The first deployment builds three images on the instance. If deployments stop with
*"Command timed out"*, raise the command timeout by adding `.ebextensions/p3-timeout.config` to the repository:
```yaml
option_settings:
  aws:elasticbeanstalk:command:
    Timeout: 1800
```
If the **Docker build** itself times out (log line *"Command timed out after 300 seconds"* during the build), use
pre-built images instead (B5.3).

## B5. Deploy

### B5.1 With the EB console
1. On your PC: `.\p3.cmd bundle`. This creates `dist\multideplo-eb-bundle.zip` with `docker-compose.yml`,
   `project3-ai-pipeline\`, `ruhrohgue-deployment\` and any `.ebextensions\` / `.platform\` folders. It leaves out
   tests, `node_modules`, models and `.env`.
   *If your RuhRohgue deployment needs other files, add them to the zip or use B5.2.*
2. EB console → `<eb-env>` → **Upload and deploy** → choose the zip → version label, e.g. `p3-v1.1` → **Deploy**.

### B5.2 With the EB CLI
```powershell
cd C:\path\to\multideplo
eb init        # once: choose <region> and the existing application
eb use <eb-env>
git add -A; git commit -m "Project 3 v1.1"
eb deploy --label p3-v1.1
eb events -f   # follow progress (Ctrl+C to stop)
eb health
```
`eb deploy` deploys the last **commit** (uncommitted changes are not included), unless a `.ebignore` file exists.

### B5.3 Fallback: pre-built images from Amazon ECR
Use this if builds on the t3.medium time out, or to keep builds off the production instance.
1. Create repositories: `aws ecr create-repository --repository-name project3/ai-consumer-app` (repeat for
   `project3/laya-engine` and `project3/llama-engine`).
2. Log in, build, tag and push from your PC (`<acct>` = your AWS account id):
   ```powershell
   $reg = "<acct>.dkr.ecr.<region>.amazonaws.com"
   aws ecr get-login-password --region <region> | docker login --username AWS --password-stdin $reg
   docker compose build llama-engine laya-engine ai-consumer-app
   foreach ($n in "ai-consumer-app","laya-engine","llama-engine") {
     docker tag "project3/${n}:latest" "$reg/project3/${n}:v1.1"
     docker push "$reg/project3/${n}:v1.1"
   }
   ```
   On an ARM laptop, add `--platform linux/amd64` builds (`docker buildx build --platform linux/amd64 …`),
   because the t3.medium is x86-64.
3. In the EB copy of `docker-compose.yml`, replace each `build:` block with
   `image: <acct>.dkr.ecr.<region>.amazonaws.com/project3/<name>:v1.1`.
4. Attach **AmazonEC2ContainerRegistryReadOnly** to the instance role and deploy as in B5.1 or B5.2.

### B5.4 What happens on the first deployment
1. EB unpacks the bundle into `/var/app/current`, writes `.env` from the environment properties, and runs
   Docker Compose.
2. Images are built or pulled, then the containers start (a few minutes).
3. The engines download their weights (typically 1–3 minutes on AWS).
4. The dashboard answers immediately, with engines reported as starting until the downloads finish.

## B6. Verify on the instance

Open a shell: *EC2 console → Instances → select the EB instance → Connect → Session Manager → Connect*, or
`aws ssm start-session --target <instance-id>`. Then:

```bash
sudo docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
# expect: ai-consumer-app (healthy), laya-engine (healthy), llama-engine (healthy), [p3-cloudflared]

cd /var/app/current
PORT=$(sudo grep -E '^P3_PUBLIC_PORT=' .env | cut -d= -f2); PORT=${PORT:-80}
TOKEN=$(sudo grep -E '^X_ADMIN_TOKEN=' .env | cut -d= -f2)

curl -s http://127.0.0.1:$PORT/health                                   # {"status":"ok"}
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:$PORT/api/status   # 401
curl -s -H "X-API-Key: $TOKEN" http://127.0.0.1:$PORT/api/status          # "ready":true
curl -s -H "X-API-Key: $TOKEN" -H 'Content-Type: application/json' \
     -d '{"text":"Where can I see the Night Watch?"}' http://127.0.0.1:$PORT/api/process

sudo ss -tlnp | grep -E ':(80|8088|8080|8000)\b'
# Path 1: only :80 (docker-proxy). Path 2: only 127.0.0.1:8088. Never :8080 or :8000.

sudo docker stats --no-stream
sudo docker inspect -f '{{.Name}} OOMKilled={{.State.OOMKilled}} restarts={{.RestartCount}}' \
     ai-consumer-app laya-engine llama-engine
sudo docker logs --tail 50 laya-engine
sudo docker logs --tail 50 p3-cloudflared     # Path 2: look for "Registered tunnel connection"
```

**Logs without a shell:** EB console → **Logs → Request logs → Last 100 lines** (or *Full*). Useful files:
`/var/log/eb-engine.log` (deployment), `/var/log/eb-docker/containers/<service>/` and the `docker logs` output.
To keep logs, enable *Configuration → Updates, monitoring, and logging → Instance log streaming to CloudWatch Logs*.

## B7. Test remotely from your PC

Complete Part C first. Then:

### B7.1 Automated remote smoke test
```powershell
$env:P3_API_KEY = "<TOKEN>"
.\p3.cmd test -BaseUrl https://ai.ruhrohgue.dev -OriginHost <eb-cname>
```

| Check | What it proves |
|---|---|
| via Cloudflare | the response carries a `CF-RAY` header, so traffic passes through Cloudflare |
| liveness, engines ready, react dashboard, classify, generate, full pipeline, async job, input validation | the same as locally, end to end through Cloudflare |
| auth enforced | requests without a key or with a wrong key are rejected: 401 from the app, 403 from a Cloudflare WAF rule, or 503 from a Cloudflare challenge are all accepted |
| origin locked | ports 80, 443, 8088, 8080 and 8000 on `<eb-cname>` refuse direct connections (Cloudflare cannot be bypassed) |

The script sends the key on every request, including the page and asset requests. The Cloudflare skip rule in
C4.2 relies on this to let the test through "I'm Under Attack". If you use Cloudflare Access (C5), also set
`$env:CF_ACCESS_CLIENT_ID` and `$env:CF_ACCESS_CLIENT_SECRET`.

### B7.2 Browser test
Run the manual test cases in A9.3 (1–9 and 12) on `https://ai.ruhrohgue.dev`. With "I'm Under Attack" on, you first
see Cloudflare's "Just a moment…" check, then the dashboard. If the dashboard later shows *"Unexpected non-JSON
response… reload the page"*, your Cloudflare challenge clearance expired; reload the page.

### B7.3 Negative tests from the command line
```powershell
curl.exe -sI https://ai.ruhrohgue.dev/health                           # cf-ray header present
curl.exe -s -o NUL -w "%{http_code}`n" https://ai.ruhrohgue.dev/api/status   # 403, 503 or 401: never 200
curl.exe -s -m 5 http://<eb-cname>/health                                # must time out or be refused
curl.exe -s -o NUL -w "%{http_code}`n" https://ai.ruhrohgue.dev/docs         # 404 (or 403 from WAF)
```

## B8. Operate

| Task | How |
|---|---|
| **Update** | change the code, rebuild the bundle or commit, deploy (B5). The model volumes are kept. |
| **Roll back** | EB console → *Application versions* → select the previous version → *Deploy* |
| **Rotate the token** | generate a new one (B4.1), update `X_ADMIN_TOKEN` in EB **and** in the Cloudflare rules (C4.2), then give the new key to users |
| **Change labels** | EB property `PIPELINE_LABELS` (server default) and/or edit labels in the dashboard per request |
| **Restart one engine** | on the instance: `sudo docker restart laya-engine` |
| **Re-download models** | on the instance: `sudo docker volume rm` the model volume after stopping the engine, then redeploy (normally never needed) |
| **Watch health** | EB console → *Health* (enhanced health), plus `docker stats` for memory |
| **Disk space** | `df -h /`; clean old images with `sudo docker image prune -f` |

## B9. Remote troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Deployment fails: `port is already allocated` / `address already in use` on 80 | RuhRohgue already publishes port 80 | use Path 1b or Path 2 (B2) |
| Deployment fails: `Command timed out` | slow image builds | B4 step 5; otherwise B5.3 |
| `/api/*` answers **503** "API key not configured" | `X_ADMIN_TOKEN` missing or empty, or a `.env` was bundled | set the property (B4); remove `.env` from the bundle |
| Dashboard says locked with the correct key | the token in EB differs from the one you typed, or the Cloudflare token rule uses an old value | compare the EB property with the Cloudflare rules (C4.2) |
| Engines never become ready | the instance has no outbound internet (private subnet without NAT) or Hugging Face is blocked | allow outbound HTTPS (443), or use pre-seeded images or models |
| A container keeps restarting | OOM (`OOMKilled=true`) | check `docker stats`; lower `LLAMA_CTX`/`LLAMA_THREADS`; see the memory budget |
| Cloudflare **521** | nothing is listening on the origin port | check `docker ps` and `P3_PUBLIC_PORT` |
| Cloudflare **522** | the security group blocks Cloudflare, or the wrong port | C2.4: the prefix list must include all Cloudflare ranges on the right port |
| Cloudflare **524** | the origin took longer than 100 s | lower `LLM_MAX_TOKENS`; use `/api/jobs` for long work |
| Cloudflare **525/526** | SSL mode Full/Full (strict) against a plain-HTTP origin | Path 1: set this hostname to Flexible (C2.2), or move to Path 2 |
| Cloudflare **1033** / 530 | tunnel not running or wrong token | `docker logs p3-cloudflared`; check `COMPOSE_PROFILES=tunnel` and `CF_TUNNEL_TOKEN` |
| Dashboard loads but stays unstyled or blank | Cloudflare injected a script that the page's security policy blocks (Rocket Loader, Email Obfuscation) | turn these off for the hostname (C4.4) |

---

# Part C — Interfacing with Cloudflare

## C0. What Cloudflare does here, and what the app does

| Layer | Configured in | Purpose |
|---|---|---|
| DNS + proxy (orange cloud) or Tunnel | Cloudflare | hides the origin, terminates HTTPS |
| TLS mode, Always Use HTTPS | Cloudflare | encryption from the browser to Cloudflare (and, with Path 2, onward to the origin) |
| "I'm Under Attack" (Security Level) | Cloudflare | JavaScript challenge before anyone reaches the app |
| WAF custom rules ("token match") | Cloudflare | block `/api/*` calls without the right `X-API-Key` at the edge |
| Security group / prefix list | AWS | only Cloudflare can reach the origin (Paths 1/1b) |
| `X-API-Key` check, rate limit, security headers | the app | the last line of defence; works even if Cloudflare is misconfigured |

The app reads the real visitor IP from Cloudflare's `CF-Connecting-IP` header for its rate limit
(`TRUST_CF_CONNECTING_IP=true`). That is only safe if the origin accepts connections from Cloudflare alone, which is
true for Path 2, and for Paths 1/1b only after C2.4.

## C1. Before you start

- Log in at <https://dash.cloudflare.com> and select the zone **ruhrohgue.dev**.
- Note the zone's current **SSL/TLS mode** (*SSL/TLS → Overview*). RuhRohgue depends on it, so **never change it
  zone-wide** for Project 3; use per-hostname rules instead.
- Choose the hostname, e.g. `ai.ruhrohgue.dev`. A separate hostname keeps all rules for Project 3 isolated.

## C2. Path 1 / 1b — proxied DNS to the EB origin

**C2.1 · DNS record.** *DNS → Records → Add record*:
Type `CNAME`, Name `ai`, Target `<eb-cname>`, Proxy status **Proxied** (orange cloud), TTL Auto.

**C2.2 · TLS mode for this hostname only.** The origin speaks plain HTTP, so this hostname needs **Flexible**.
*Rules → Configuration Rules → Create rule*:
- If: *Hostname* equals `ai.ruhrohgue.dev`
- Then: *SSL* → **Flexible**

**C2.3 · Force HTTPS.** *SSL/TLS → Edge Certificates*: **Always Use HTTPS** on; **Minimum TLS Version** 1.2.
(HSTS is optional. Only enable it once you are sure every subdomain works over HTTPS.)

**C2.4 · Lock the origin to Cloudflare.** Create a prefix list of Cloudflare's IPv4 ranges and allow only that
list on the origin port.

In PowerShell (AWS CLI configured):
```powershell
$region = "<region>"
# 1. Cloudflare's current IPv4 ranges (15 at the time of writing)
$cidrs = (Invoke-RestMethod https://www.cloudflare.com/ips-v4) -split "`n" | ForEach-Object { $_.Trim() } | Where-Object { $_ }
$entries = $cidrs | ForEach-Object { "Cidr=$_,Description=cloudflare" }
# 2. Customer-managed prefix list
$pl = aws ec2 create-managed-prefix-list --region $region --prefix-list-name cloudflare-ipv4 `
        --address-family IPv4 --max-entries 25 --entries $entries --query "PrefixList.PrefixListId" --output text
$pl
# 3. The EB instance's security group
$sg = aws ec2 describe-instances --region $region `
        --filters "Name=tag:elasticbeanstalk:environment-name,Values=<eb-env>" "Name=instance-state-name,Values=running" `
        --query "Reservations[0].Instances[0].SecurityGroups[?contains(GroupName,'AWSEBSecurityGroup')].GroupId | [0]" --output text
$sg
```
Then in the console (*EC2 → Security Groups → `$sg` → Edit inbound rules*):
- **Add:** Custom TCP, port **80** (Path 1) or **8088** (Path 1b), Source = the prefix list `cloudflare-ipv4`.
- **Remove:** the rule for the same port with source `0.0.0.0/0` (and `::/0`).

> **Warning — RuhRohgue shares this security group and port 80.** Removing `0.0.0.0/0` on port 80 also cuts
> *direct* access to RuhRohgue. That is correct only if RuhRohgue is also served through Cloudflare.
>
> **Warning — EB manages this security group.** Re-check the inbound rules after every environment
> configuration change, and remove the open rule again if EB restored it. Keep the prefix list current:
> Cloudflare publishes changes at <https://www.cloudflare.com/ips/>. Path 2 avoids both issues.

**C2.5 · Path 1b only — send traffic to port 8088.** *Rules → Origin Rules → Create rule*:
If *Hostname* equals `ai.ruhrohgue.dev` → *Destination Port* → **Rewrite to 8088**. (Check that your plan includes Origin
Rules and has a rule slot free.)

Now continue with C4.

## C3. Path 2 — Cloudflare Tunnel (recommended)

The connector container `p3-cloudflared` opens outbound connections to Cloudflare. Visitors reach the app only
through them. No inbound port, no security-group change and no Flexible TLS are needed.

**C3.1 · Create the tunnel.** Cloudflare dashboard → **Zero Trust** (*Networks → Tunnels*; older dashboards:
*Access → Tunnels*) → **Create a tunnel** → type **Cloudflared** → name `p3-ai` → **Save**.
On the install screen choose **Docker**. The shown command ends with `--token eyJ…`. Copy only the token (everything
after `--token `). It is a secret.

**C3.2 · Publish the hostname.** In the tunnel → **Public hostname** / **Published application routes** → **Add**:
- Subdomain `ai`, Domain `ruhrohgue.dev`, Path empty
- Service **Type** `HTTP`, **URL** `ai-consumer-app:8088`

Cloudflare creates the proxied DNS record for you. If an `ai` record already exists (from Path 1), delete it first.

**C3.3 · EB properties.** Set (B4 step 2) `COMPOSE_PROFILES=tunnel`, `CF_TUNNEL_TOKEN=<token>`,
`P3_BIND_ADDR=127.0.0.1` and `P3_PUBLIC_PORT=8088`, then deploy or let the configuration update finish.

**C3.4 · Verify.**
- Zero Trust → Tunnels: `p3-ai` shows **HEALTHY**.
- On the instance: `sudo docker logs p3-cloudflared` shows `Registered tunnel connection` (normally 4 times).
- `sudo ss -tlnp | grep 8088` shows `127.0.0.1:8088` only.
- From your PC: `.\p3.cmd test -BaseUrl https://ai.ruhrohgue.dev -OriginHost <eb-cname>`.

**C3.5 · Why the connector cannot reach the engines.** It sits only on the `p3-edge` network together with
`ai-consumer-app`. Even a wrongly typed service URL (e.g. `llama-engine:8080`) cannot expose an engine.

**C3.6 · Optional: try the tunnel from your laptop first.** Create a second tunnel (e.g. `p3-ai-dev`) with
hostname `ai-dev.ruhrohgue.dev` → `ai-consumer-app:8088`, put `COMPOSE_PROFILES=tunnel` and
`CF_TUNNEL_TOKEN=<dev token>` in your local `.env`, and run `.\p3.cmd up`. Stop it with `.\p3.cmd down`.
Remove both lines again afterwards.

## C4. Security settings (all paths)

### C4.1 "I'm Under Attack" for this hostname only
*Rules → Configuration Rules → Create rule*: If *Hostname* equals `ai.ruhrohgue.dev` → *Security Level* → **I'm Under Attack**.
(Setting it on *Security → Settings* instead switches it on for the whole zone, including RuhRohgue.)

- Browsers get a short "Just a moment…" check, then a clearance cookie. The dashboard's API calls carry that
  cookie, so they work until it expires (*Security → Settings → Challenge Passage*, default 30 minutes). After
  that the dashboard asks you to reload.
- Scripts (the smoke test, `curl`) can't solve the challenge. The skip rule below lets requests with the correct
  key through.
- **Bot Fight Mode** (*Security → Bots*) cannot be skipped by rules and will challenge scripts. Leave it off for
  this zone, or use Super Bot Fight Mode (skippable) on paid plans.

### C4.2 WAF custom rules ("token match")
*Security → WAF → Custom rules → Create rule*. Create them in this order. In the Expression Builder choose
**Edit expression** and paste. Replace `<TOKEN>` with the value of `X_ADMIN_TOKEN` (hex only, so no escaping is
needed). Header names must be written in lowercase.

**Rule 1 — "P3 trusted clients skip challenge"** · Action **Skip** → tick **Security Level** and
**Browser Integrity Check** (and *All Super Bot Fight Mode rules* if shown):
```cloudflare
(http.host eq "ai.ruhrohgue.dev" and any(http.request.headers["x-api-key"][*] eq "<TOKEN>"))
```

**Rule 2 — "P3 API token match"** · Action **Block**:
```cloudflare
(http.host eq "ai.ruhrohgue.dev" and starts_with(http.request.uri.path, "/api/") and not any(http.request.headers["x-api-key"][*] eq "<TOKEN>"))
```
The rule is limited to `/api/` on purpose. A browser's first page load (`GET /`) and its asset requests carry no
custom header; a rule on every path would block the dashboard itself.

**Rule 3 — "P3 block scanner paths"** · Action **Block** (optional):
```cloudflare
(http.host eq "ai.ruhrohgue.dev" and (http.request.uri.path in {"/docs" "/redoc" "/openapi.json" "/classic"} or starts_with(http.request.uri.path, "/.") or starts_with(http.request.uri.path, "/wp-")))
```
Remove `"/classic"` from the list if operators should keep using the old console.

> **Note:** the token now lives in two places, EB and Cloudflare. When you rotate it (B8), update both.
> The Free plan allows 5 custom rules. If you prefer not to copy the token into Cloudflare, skip rules 1–2:
> the app still rejects wrong keys itself (401), but then scripts cannot pass "I'm Under Attack".

### C4.3 Rate limiting at the edge (optional)
*Security → WAF → Rate limiting rules → Create rule* (if your plan has one available):
If *Hostname* equals `ai.ruhrohgue.dev` and *URI Path* starts with `/api/` → **30 requests per 10 seconds** per IP → **Block** for
10 seconds. The app has its own limit as well (60 per minute per IP, `RATE_LIMIT_PER_MINUTE`).

### C4.4 Features to switch off for this hostname
The dashboard sends a strict Content-Security-Policy (scripts only from its own origin). Cloudflare features
that inject scripts into pages are blocked by it and can break the page. *Rules → Configuration Rules → Create
rule* (or add to the rule from C4.1): Hostname equals `ai.ruhrohgue.dev` →
- **Rocket Loader:** Off
- **Email Obfuscation:** Off
- also don't enable automatic Web Analytics injection or Zaraz for this hostname.

### C4.5 Caching
The defaults are correct: Cloudflare caches the hashed `/assets/*` files (the app marks them immutable), and does
not cache the page or the API (the app sends `no-store`). **Do not** create a "Cache Everything" rule for this
hostname. After a deployment no purge is needed, because new builds use new asset file names.

### C4.6 Timeouts
Cloudflare waits at most **100 seconds** for the origin (on Free, Pro and Business plans), then shows error 524. A
full pipeline run normally takes seconds. If you raise `LLM_MAX_TOKENS` a lot, or many users queue at once, use
the async API (`POST /api/jobs`, then poll `GET /api/jobs/{id}`).

## C5. Optional: Cloudflare Access (personal logins)

Instead of, or in addition to, one shared key: **Zero Trust → Access → Applications → Add an application →
Self-hosted**:
- Application domain `ai.ruhrohgue.dev`; session duration e.g. 8 hours.
- Policy **Allow** → Include → *Emails* → the people who may use the dashboard (or an identity provider group).

Everyone now logs in (one-time e-mail code or SSO) before the dashboard loads. Keep the `X-API-Key` as a second
factor.

For scripts (the smoke test): **Access → Service credentials → Service Tokens → Create** → add a policy with
action **Service Auth** that includes this token. Then:
```powershell
$env:CF_ACCESS_CLIENT_ID     = "<client id>.access"
$env:CF_ACCESS_CLIENT_SECRET = "<client secret>"
$env:P3_API_KEY              = "<TOKEN>"
.\p3.cmd test -BaseUrl https://ai.ruhrohgue.dev
```
`p3.ps1` adds the `CF-Access-Client-Id` / `CF-Access-Client-Secret` headers automatically when these variables are set.

## C6. Cloudflare verification checklist

| # | Check | Command / place | Expected |
|---|---|---|---|
| 1 | Proxied | `curl.exe -sI https://ai.ruhrohgue.dev/health` | `server: cloudflare` and a `cf-ray` header |
| 2 | HTTPS forced | `curl.exe -sI http://ai.ruhrohgue.dev/` | 301 to `https://` |
| 3 | Challenge active | open the site in a private browser window | "Just a moment…" then the dashboard |
| 4 | Token match | `curl.exe -s -o NUL -w "%{http_code}" https://ai.ruhrohgue.dev/api/status` | 403 (WAF) or 503 (challenge) |
| 5 | Skip rule | `curl.exe -s -H "X-API-Key: <TOKEN>" https://ai.ruhrohgue.dev/api/status` | JSON with `"ready":true` |
| 6 | Origin locked | `curl.exe -s -m 5 http://<eb-cname>/health` | timeout or refused |
| 7 | Full test | `.\p3.cmd test -BaseUrl https://ai.ruhrohgue.dev -OriginHost <eb-cname>` | ALL CHECKS PASSED |
| 8 | Events | Cloudflare → *Security → Events* | the request blocked in check 4 is listed with the rule "P3 API token match" |

---

# Part D — Reference

## D1. Settings (environment variables)

Set them locally in `.env`, and on EB as environment properties.

| Variable | Default | Purpose |
|---|---|---|
| `X_ADMIN_TOKEN` | — (required in production) | admin key; becomes `API_KEY` inside the app |
| `P3_PUBLIC_PORT` | `80` | EB host port for the app (laptop: always 8088) |
| `P3_BIND_ADDR` | `0.0.0.0` | EB host address; `127.0.0.1` with the Tunnel |
| `COMPOSE_PROFILES` | empty | `tunnel` starts the Cloudflare connector |
| `CF_TUNNEL_TOKEN` | empty | Cloudflare Tunnel token |
| `CLOUDFLARED_VERSION` | `2026.12.2` | connector image tag; pin it for reproducible deploys |
| `TRUST_CF_CONNECTING_IP` | `true` (EB), `false` (laptop) | use Cloudflare's client IP for rate limiting |
| `RATE_LIMIT_PER_MINUTE` | `60` | API requests per client IP per minute (0 = off) |
| `ENABLE_DOCS` | `false` (EB), `true` (laptop) | Swagger at `/docs` |
| `PIPELINE_LABELS` | `monument,sight,art,complaint` | default labels when a request sends none |
| `CONFIDENCE_THRESHOLD` | `0.45` | below this the route becomes `uncertain` |
| `LLM_MAX_TOKENS` / `LLM_TEMPERATURE` | `200` / `0.3` | reply length and creativity |
| `OUTPUT_WEBHOOK_URL` | empty | POST every finished async job here |
| `LLAMA_THREADS` / `LLAMA_CTX` | `2` / `2048` | SmolLM CPU threads and context size |
| `LLAMA_IMAGE` | `ghcr.io/ggml-org/llama.cpp:server@sha256:78a923e7…` | pinned by digest; update deliberately |
| `LAYA_BACKEND` | `onnx` | `mock` = keyword matcher (testing only) |
| `LAYA_MODEL_REPO` / `LAYA_ONNX_FILE` | ModernBERT-base zero-shot / `onnx/model_quantized.onnx` | Laya model |
| `LAYA_MAX_LENGTH` / `LAYA_THREADS` | `512` / `1` | Laya input length and threads |
| `HF_TOKEN` | empty | Hugging Face token (only for gated models or rate limits) |
| `HF_ENDPOINT_FALLBACK` | empty | mirror (S3/CloudFront, same `{repo}/resolve/{revision}/{file}` layout) used if Hugging Face is unreachable |
| `LLAMA_MODEL_URL_FALLBACK` | empty | mirror URL for the SmolLM GGUF, tried if the primary download fails |
| `P3_SWAP_MB` | `2048` | size of the swap file the EB prebuild hook creates (`.platform/hooks/prebuild/01_swap.sh`) |
| `JOB_DB_PATH` | `/data/jobs.db` (compose) | SQLite file on the `p3-consumer-data` volume; async jobs survive restarts and deploys. Empty = memory only |

`docker-compose.yml` fixes `NODE_ENV=production` and `REQUIRE_API_KEY=true`. Together they make the app refuse all API
calls (503) when no key is configured.

## D2. Ports

| Port | Where | Who may reach it |
|---|---|---|
| 8088 | `ai-consumer-app` container | the host port mapping, the Tunnel connector |
| 80 / 8088 | EB host (Path 1 / 1b) | Cloudflare only (prefix list) |
| 127.0.0.1:8088 | laptop; EB host with Path 2 | the local machine only |
| 8000 | `laya-engine` | `ai-consumer-app` only (no host mapping) |
| 8080 | `llama-engine` | `ai-consumer-app` only (no host mapping) |
| 18000 / 18080 | laptop, `debug` mode only | the local machine |

## D3. API summary

| Method & path | Key | Returns |
|---|---|---|
| `GET /` | no | dashboard |
| `GET /health` | no | `{"status":"ok"}` |
| `GET /api/status` | yes | engine readiness, queue, configuration |
| `POST /api/process` | yes | `route`, `confidence`, `classification`, `response`, `decision`, `generation`, `errors`, `timings_ms`, `status` |
| `POST /api/classify` | yes | label, confidence, scores |
| `POST /api/generate` | yes | text |
| `POST /api/jobs` / `GET /api/jobs/{id}` | yes | async job id / job result |

## D4. Status and error codes

| Code | Source | Meaning |
|---|---|---|
| 200 + `"status":"ok"` | app | both engines answered |
| 200 + `"status":"partial"` | app | one engine failed; see `errors` |
| 401 | app | missing or wrong `X-API-Key` |
| 403 | Cloudflare | blocked by a WAF rule (e.g. token match) |
| 404 | app | unknown path, or `/docs` in production |
| 422 | app | invalid input (empty text, more than 10 labels, …) |
| 429 | app / Cloudflare | rate limit, or job queue full |
| 502 | app | engine error on `/api/classify` or `/api/generate` |
| 503 | app | no key configured on the server (fail closed) |
| 503 | Cloudflare | "I'm Under Attack" challenge page (HTML) |
| 521 / 522 / 524 | Cloudflare | origin down / unreachable (security group) / slower than 100 s |
| 525 / 526 | Cloudflare | TLS mode doesn't match the origin |
| 1033 / 530 | Cloudflare | tunnel not connected |

## D5. Memory budget on the t3.medium (4 GB)

| Component | Limit |
|---|---|
| RuhRohgue (Project 1) | ≈ 1,200 MB |
| laya-engine | 550 MB |
| llama-engine | 400 MB |
| ai-consumer-app | 150 MB |
| p3-cloudflared (Path 2) | 96 MB (uses ≈ 30–60 MB) |
| OS, Docker, page cache | the rest (≈ 1.7 GB) |

## D6. Go-live checklist

- [ ] `X_ADMIN_TOKEN` is set in EB, 64 random hex characters, and stored in a password manager
- [ ] no `.env` in the repository or the bundle
- [ ] the exposure path is chosen (B2); no port-80 conflict with RuhRohgue
- [ ] the root volume is 20 GB or more
- [ ] `.\p3.cmd test -BaseUrl https://ai.ruhrohgue.dev -OriginHost <eb-cname>` passes, including **origin locked**
- [ ] Path 1/1b: the prefix list is on the security group and `0.0.0.0/0` is removed for the port; the SSL rule is Flexible for this hostname only
- [ ] Path 2: the tunnel is HEALTHY; `ss -tlnp` shows 127.0.0.1:8088 only
- [ ] the WAF rules (C4.2) are in the right order, with the current token
- [ ] "I'm Under Attack" is scoped to this hostname only; RuhRohgue is unaffected
- [ ] Rocket Loader and Email Obfuscation are off for this hostname
- [ ] `/docs` returns 404 in production
- [ ] the image versions (`LLAMA_IMAGE`, `CLOUDFLARED_VERSION`) are pinned
- [ ] CloudWatch log streaming is on (optional but recommended)
- [ ] a rollback version exists in *Application versions*

## D7. Sources

- AWS: Elastic Beanstalk Docker Compose and environment properties —
  <https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/create_deploy_docker.container.console.html>,
  <https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/environments-cfg-softwaresettings.html>;
  customer-managed prefix lists — <https://docs.aws.amazon.com/vpc/latest/userguide/working-with-managed-prefix-lists.html>
- Cloudflare: IP ranges — <https://www.cloudflare.com/ips/>; SSL/TLS modes —
  <https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/>; WAF skip options —
  <https://developers.cloudflare.com/waf/custom-rules/skip/options/>; header field —
  <https://developers.cloudflare.com/ruleset-engine/rules-language/fields/reference/http.request.headers/>;
  Origin Rules — <https://developers.cloudflare.com/rules/origin-rules/features/>; running `cloudflared` in Docker —
  <https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/downloads/update-cloudflared/>

## Measured performance (30-31 December 2026)

Measured on a Windows 11 laptop with Docker Desktop (limits as in compose), not on the t3.medium. 20 calls to
`/api/process` (Laya decision plus a 200-token reply), five different prompts, no other load:

| | median | p95 | max |
|---|---|---|---|
| Whole request | 388 ms | 2.4 s | 2.9 s |
| Laya decision | 67 ms | 108 ms | 295 ms |
| SmolLM2-135M reply | 285 ms | 2.3 s | 2.8 s |

Memory in use: ai-consumer-app 51 MiB of 150, llama-engine 126 MiB of 400 (135M), laya-engine 253 MiB of 550.

SmolLM2-360M against 135M, same pinned llama.cpp image, 400 MB and 1.5 CPU limits, four prompts: median reply 1.7 s
against 1.6 s; memory about 280-300 MiB against about 120 MiB. 360M answered correctly where 135M invented facts
(the Night Watch: Rembrandt, Amsterdam, against a made-up "John Taylor"). That is why 360M is now the default. The full stack with 360M, same 20-call test: whole request median 1.1 s (p95 2.4 s),
Laya 76 ms, reply 1.0 s; llama-engine 276 MiB of 400, laya-engine 269 MiB of 550, ai-consumer-app 39 MiB of 150.

On the t3.medium, repeat this with `.\p3.cmd status` and a few calls while Project 1 is busy. If Project 1 suffers, lower
`LLAMA_THREADS` to 1.

## Disk space on Elastic Beanstalk

Images take about 1 GB, the models about 400 MB (360M), plus build cache and logs. Set the environment's **root volume
to at least 20 GB** (Configuration, Instances, Root volume; this replaces the instance, so do it in a quiet moment and
for the whole environment, which Project 1 shares). The postdeploy hook `.platform/hooks/postdeploy/01_prune.sh`
removes dangling images and build cache older than 7 days after every deploy; it never touches running containers or the
model volumes. Check with `df -h /` on the instance.
