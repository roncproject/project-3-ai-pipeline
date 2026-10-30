# Project 3 – AI Node Pipeline: Build Report

*Prepared for ron.c.project · 28 September 2026 · Deliverable: `multideplo-project3.zip`*

## 1. Summary

I built the Project 3 AI Processing Subsystem from the architecture spec as a working Docker Compose stack.
It drops into the `multideplo` repo next to Project 1 (RuhRohgue) and targets the AWS Elastic Beanstalk
t3.medium instance. A one-command workflow runs and tests it on a Windows 11 laptop.

| Component | What was built |
|---|---|
| **llama-engine** (SmolLM) | The official llama.cpp server image plus a fixed, baked-in boot script. On first boot it downloads SmolLM2-135M-Instruct Q4_K_M (about 105 MB) from the Hugging Face CDN, then starts `llama-server` with `-c 2048 -t 2 -np 1`. |
| **laya-engine** (Laya AI) | A new `laya-serve` service: FastAPI plus onnxruntime running **ModernBERT-base zero-shot (int8 ONNX, ~151 MB)**. `POST /predict` returns the chosen label and a probability for every candidate label. There is no PyTorch in the image. |
| **ai-consumer-app** | A FastAPI orchestrator, and the only client of both engines. It classifies (System 1), routes, then generates (System 2). It offers a sync API, an async job queue with optional webhook push, an API-key option, and a browser test console. |
| **Windows tooling** | `p3.cmd` / `p3.ps1` with `up`, `mock`, `test`, `status`, `logs`, `open`, `down`, `reset`, `unittest`, `debug`, and `bundle` (builds the EB source zip). |
| **Tests** | 21 Python unit tests (10 Laya, 11 consumer) and an 8-check end-to-end smoke test (`p3 test`). |

## 2. What I verified, and what I could not

My build environment has **no running Docker daemon and no access to Hugging Face or the container
registries**. So I tested every layer I could reach directly:

| Verified ✅ | Not verified here ⚠️ |
|---|---|
| All 21 unit tests pass. The Laya ONNX path was exercised with a synthetic ONNX model and tokenizer of the same interface (tokenize → onnxruntime → NLI softmax, truncation keeps the hypothesis). | `docker build` of the three images and a real `docker compose up` |
| End-to-end over real HTTP: three services on separate ports (Laya in mock mode, a stub LLM, the consumer). Sync pipeline, async jobs, status, console. | Inference with the **real** ModernBERT and SmolLM weights: answer quality, latency, actual RAM |
| `p3.ps1` parses cleanly and `p3 test` passes (and fails correctly when the LLM is down) under PowerShell 7 | Running under **Windows PowerShell 5.1** on a real Windows 11 machine |
| `entrypoint-llama.sh`: first-boot download, cached restart, clean failure (no half-written model) on HTTP 404 | Deployment on Elastic Beanstalk |
| Laya downloader: download, cache hit, retry, then failure | |
| All four compose files validated with `docker compose config` | |
| Test console rendered and clicked through in headless Chromium (screenshot in `docs/`) | |

**Recommended first run on your laptop:** `p3 mock`, `p3 test`, `p3 down`, `p3 up`, `p3 test`, `p3 status`.
The last step shows real RAM use against the limits.

## 3. Problems found in the spec, and how I resolved them

1. **The model URL does not exist.** `HuggingFaceTB/SmoLLM-135M-Instruct-GGUF/…/SmoLLM-135M-Instruct-Q4_K_M.gguf`
   returns an error; "SmoLLM" is a misspelling and that repo has no Q4_K_M file. I switched to
   `bartowski/SmolLM2-135M-Instruct-GGUF` → `SmolLM2-135M-Instruct-Q4_K_M.gguf`. SmolLM2 is the newer and
   stronger version at the same size. The URL is configurable through `LLAMA_MODEL_URL`.
2. **The image name is outdated.** llama.cpp moved from `ghcr.io/ggerganov/…` to
   `ghcr.io/ggml-org/llama.cpp:server`.
3. **The binary path is wrong.** The spec runs `/llama.cpp/server`; current images ship `/app/llama-server`.
   The boot script now looks for the binary in several known locations.
4. **The script would crash on Windows checkouts.** Bind-mounting `entrypoint-llama.sh` breaks with
   `\r: not found` if Git converts line endings to CRLF. I bake the script into a thin image and strip CRs at
   build time, and `.gitattributes` forces LF.
5. **The download was not safe.** `curl -L -o` without `--fail` saves an HTML error page as the "model", and
   an interrupted download is later treated as cached. Now it uses `--fail --retry`, writes to a `.part` file,
   and does an atomic rename.
6. **`laya-serve:latest` is not a public image**, so `docker compose up` would fail. I built it
   (see §4.2) with a clear contract: `POST /predict`, `GET /health`, `GET /info`.
7. **ModernBERT-*large* does not fit in 550 MB.** Its 395M parameters come to about 1.6 GB in fp32 and
   about 400 MB even in int8, before runtime and activations. I used **ModernBERT-base** (int8 ONNX, 151 MB)
   as the default. Large can be tried with `LAYA_MODEL_REPO=MoritzLaurer/ModernBERT-large-zeroshot-v2.0`,
   but I expect OOM kills at 550M.
8. **`version: '3.8'` is obsolete** in Compose v2 and only produces a warning, so I removed it.
9. **Bind-mounted model folder on EB.** `./project3-ai-pipeline/models` lives under `/var/app/current`,
   which EB replaces on every deploy, so the models would re-download each time. I switched to **named
   volumes** (`p3-llama-models`, `p3-laya-models`), which survive restarts and redeploys. `.gitignore` is kept
   and extended.

## 4. Design decisions

### 4.1 Network isolation and exposure
- A dedicated `p3-ai-net` bridge network. Project 1 is not attached, and the engines publish **no host ports**.
- It is not `internal: true`, because the engines need outbound internet for the first-boot model download.
- On EB the consumer app is also unpublished. The spec does not say who calls it (see Questions).
  Locally, an override publishes it on **127.0.0.1:8088** only.

### 4.2 Laya engine ("System 1 probabilistic decision engine")
- I chose **zero-shot NLI** (`MoritzLaurer/ModernBERT-base-zeroshot-v2.0`). Labels are configurable per
  request, with no training, and the output is a real probability per label, which fits the
  "probabilistic decision" role.
- It uses onnxruntime plus the `tokenizers` library instead of PyTorch/transformers. That makes a much
  smaller image and a lower memory footprint.
- Tuning for the budget: 1 intra-op thread, CPU memory arena disabled, one inference at a time (a lock),
  max 512 tokens and 10 labels.
- The model loads in a background thread. `/health` returns 503 until it is ready, and a failed load is
  retried every 60 s.
- `LAYA_BACKEND=mock` gives a deterministic keyword scorer for tests and the fast mock mode.

### 4.3 AI consumer app
The spec only says it "consumes inputs / pushes outputs via internal ports", so I implemented a general pipeline:
1. Laya classifies the text against the configured labels.
2. If the top confidence is at least `CONFIDENCE_THRESHOLD`, route to that label; otherwise route to
   `uncertain`, which makes SmolLM ask a clarifying question.
3. SmolLM replies with a route-specific instruction (`PIPELINE_ROUTES_JSON`).

Other properties:
- **Graceful degradation:** if one engine is down, the result is `partial` with the error listed, not an HTTP 500.
- **Async jobs** use a bounded in-memory queue (429 when full) with bounded retention, which keeps it well
  inside 150M. `OUTPUT_WEBHOOK_URL` pushes each finished job to a URL.
- Optional `API_KEY` via the `X-API-Key` header. `/health` stays open for Docker and EB health checks.
- Internal HTTP calls ignore proxy environment variables, so a corporate proxy can't break
  container-to-container traffic.

### 4.4 Resources (t3.medium)
| Service | RAM limit | CPU limit | CPU weight (`cpu_shares`) |
|---|---|---|---|
| llama-engine | 400M | 1.5 | 512 (medium) |
| laya-engine | 550M | 1.0 | 256 (low) |
| ai-consumer-app | 150M | 0.5 | 128 (low) |

The RAM limits match the spec exactly. `cpu_shares` means Project 1, at the default 1024, wins whenever the
CPU is contended. Container logs are capped (3 × 10 MB per container) so they can't fill the EB disk.

### 4.5 Windows 11 local workflow
- Docker Desktop with WSL 2. `p3.cmd` bypasses the execution policy, so no system changes are needed.
- `p3 mock` runs the whole stack in about a minute with no downloads, to check wiring, limits and the API
  contract. `p3 up` runs the real models.
- `p3 test` checks liveness, readiness, classify, generate, the full pipeline, an async job, input
  validation, and that the engines are **not** reachable from the host.
- `p3 bundle` uses `tar.exe` rather than `Compress-Archive`, because PowerShell 5.1 writes backslash paths
  that fail to unzip correctly on Linux/EB.

## 5. Suggestions

1. **Pin versions for production.** Replace the rolling `llama.cpp:server` tag with a build tag
   (`LLAMA_IMAGE=ghcr.io/ggml-org/llama.cpp:server-bXXXX`) and pin `LAYA_MODEL_REVISION` to a commit hash.
2. **Add swap on the t3.medium** (e.g. 2 GB with a `.platform/hooks/prebuild` script) as a safety net against
   OOM kills that could also hit Project 1. I did not add it, because it affects the whole instance.
3. **Bake or pre-seed the models** (e.g. from S3) if you want deploys that don't depend on Hugging Face being
   reachable. The first boot currently needs outbound HTTPS to huggingface.co.
4. **Root volume ≥ 20 GB** on EB (images about 1 GB, models about 260 MB, plus build cache and logs).
   Occasionally run `docker image prune`.
5. **Measure before tuning.** After `p3 up`, run `p3 status` and a few `/api/process` calls. My rough
   expectation (unmeasured): Laya about 0.1–0.5 s per request with 5 labels, SmolLM a few seconds per
   200-token reply on 2 vCPU. If Project 1 suffers, lower `LLAMA_THREADS` to 1.
6. **Set realistic expectations for SmolLM2-135M.** It is fast and tiny but weak at reasoning and facts. It
   suits short templated replies; for better answers, SmolLM2-360M Q4_K_M (about 270 MB) should still fit in
   400M, but needs testing.
7. **Use durable storage if jobs must survive restarts.** The in-memory queue is simple but loses pending
   jobs on restart. SQS or Redis would fix that.
8. **Add CI.** A GitHub Action that runs the unit tests and `docker compose ... mock` plus the smoke test on
   every PR.

## 6. Questions for you

1. **What should the consumer app really consume and produce?** Where do inputs come from (Project 1 calls,
   a queue such as SQS, a schedule, files), and where should outputs go? I built a generic HTTP API, an async
   job queue and a webhook. Once I know the real source and destination, this is easy to adapt.
2. **Is there an existing `laya-serve` image or codebase?** If "Laya AI" is an internal product with its own
   model or API, share its `/predict` contract and I'll align (or replace) my implementation.
3. **Which decisions should Laya make?** The default labels are `question, complaint, request, feedback, other`.
   Tell me your real categories and what each route should trigger.
4. **Should the consumer app be reachable from outside the instance** (from Project 1, an ALB, or Project 2
   on Vercel)? If so, via which port and with what authentication?
5. **Is ModernBERT-base acceptable,** given that large does not fit the 550 MB budget? Or can the budget move?
6. **Can you share the current multideplo `docker-compose.yml`** (the Project 1 service, its published ports
   and memory limits), so I can deliver a fully merged file and check for port and name conflicts?
7. **Which EB platform version** (Docker on AL2023 vs AL2) and instance volume size are you on?

## 7. Sources
- llama.cpp Docker images and server Dockerfile: github.com/ggml-org/llama.cpp (`docs/docker.md`, `.devops/cpu.Dockerfile`)
- SmolLM2 GGUF: huggingface.co/bartowski/SmolLM2-135M-Instruct-GGUF
- ModernBERT zero-shot (with ONNX variants): huggingface.co/MoritzLaurer/ModernBERT-base-zeroshot-v2.0
- EB Docker Compose environment properties (`.env`): docs.aws.amazon.com/elasticbeanstalk/latest/dg/create_deploy_docker.container.console.html
