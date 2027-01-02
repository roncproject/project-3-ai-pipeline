# Development log

How the Project 3 AI pipeline came about, the decisions that shaped it, and what was done,
day by day. A new entry is added after each working session, at the bottom of *Sessions*.

The repository's history holds one commit before this log (the initial commit of
30 October 2026). Entries from 30 December 2026 were written from the working sessions
themselves; earlier work is not reconstructed.

## Start

Project 3 of the multideplo set: an AI node pipeline with a dashboard ("System Desk").
Three containers on a private Docker network: **Laya** (a ModernBERT zero-shot classifier,
int8 ONNX) decides what a message is about, **SmolLM2-135M** (on the llama.cpp server)
writes the reply, and the **consumer app** (FastAPI plus an embedded React dashboard) is
the only public entry point. It runs next to Project 1 (RuhRohgue) on one AWS Elastic
Beanstalk t3.medium, so it has hard RAM and CPU limits and a low CPU weight. A Windows 11
workflow (`p3.cmd`) builds and tests the same stack locally.

## Design decisions

Each decision has a number, the date it was made and the reason. A later decision that
changes an earlier one says so.

1. **Pin everything the build downloads** (30 Dec 2026, #1, #2, #3). A rolling tag means
   a build can change or break with no change in the code. The llama.cpp server image is
   pinned by its digest, because the numbered `server-bNNNN` tags are not published on
   ghcr.io; the Laya model and the SmolLM weights are pinned to a Hugging Face commit;
   cloudflared to a version. Updating a pin is a deliberate change.
2. **A fallback mirror instead of baking the models into the images** (31 Dec, #5). The
   first boot needs Hugging Face. A second address (`HF_ENDPOINT_FALLBACK`,
   `LLAMA_MODEL_URL_FALLBACK`), for example S3 or CloudFront with the same path layout, is
   tried when the first fails. Images stay small and the model cache volumes stay as they
   are. The mirror itself is the owner's to set up.
3. **Jobs survive restarts without new infrastructure** (31 Dec, #7). The async queue is
   mirrored to a SQLite file on a Docker volume instead of adding SQS or Redis, which
   would cost a service and RAM on a shared instance. Finished jobs stay readable and
   unfinished ones are put back in the queue. With no path set it is memory only, as
   before.
4. **CI runs the mock stack, never the real models** (31 Dec, #6). Pull requests run the
   unit tests and an end-to-end smoke test against the mock stack (no downloads, about a
   minute). The real models are checked locally with `p3 up` and `p3 test`.

5. **SmolLM2-360M is the default reply model** (31 Dec, #10). Side by side with 135M, same
   image and the 400 MB limit: the same speed (median reply 1.7 s against 1.6 s) and about
   300 MiB in use, but correct answers where 135M invented facts. It stays well inside the
   limit. Going back is two settings (`LLAMA_MODEL_FILE`, `LLAMA_MODEL_URL`). First boot
   downloads 259 MB instead of about 105 MB.

## Sessions

### 30 October 2026
- Initial commit: the three containers, the dashboard, the Windows tooling, the manual and
  the build report.

### 30 December 2026
- Looked for open bugs: none tracked (one commit, no issues, no TODO markers). Made a list
  from the report's own suggestions and from unpinned versions, in three priorities, with an
  estimate of time for Claude and for the owner. Opened it as ten GitHub issues, #1 to #10,
  with `priority: high`, `priority: medium` and `priority: low` labels.
- High priority, #1 to #3 (PR #11): the llama.cpp image pinned by digest, `LAYA_MODEL_REVISION`
  pinned to a commit and passed through compose, the SmolLM weights' download address
  pinned to a commit, cloudflared pinned to 2026.12.2. Documented in the manual.
- Docker Desktop was not running; started it. `p3 up` built all three images and both
  engines came up; `p3 test`: all 10 checks passed.

### 31 December 2026
- PR #11 merged (squash); #1, #2 and #3 closed.
- Medium priority, #4 to #7 (PR #12), merged after CI passed:
  - **#4 swap:** `.platform/hooks/prebuild/01_swap.sh` makes a 2 GB swap file on Elastic
    Beanstalk if there is none (`P3_SWAP_MB`), swappiness 10. Only its syntax was checked;
    it needs a real instance.
  - **#5 model downloads:** fallback mirrors for both engines (decision 2). A test shows
    the mirror is used when the first address is down.
  - **#6 CI:** `.github/workflows/ci.yml` with the consumer, Laya and React tests and a
    smoke test on the mock stack. Both jobs passed on the pull request (20 s and 37 s).
    The Laya tests need the `onnx` package, which is not in `requirements.txt`; CI
    installs it.
  - **#7 durable jobs:** SQLite on the new `p3-consumer-data` volume (`JOB_DB_PATH`); a
    test restarts the queue and checks both a finished and an unfinished job. On the real
    stack a job was submitted, the app container restarted, and the job was still there.
- Tests: consumer 22, Laya 11 (run in a Python 3.12 container: the PC's Python 3.15 cannot
  build the dependencies).
- Development log added (PR #13).
- Low priority, #8 to #10:
  - **#9 measured:** 20 calls on the laptop: whole request median 388 ms, Laya 67 ms,
    reply 285 ms (135M). A first run showed 2.4 s: the client resolved `localhost` over IPv6
    first, not the stack; measuring against 127.0.0.1 fixed it. Numbers in the manual.
  - **#10 model:** compared 135M and 360M (decision 5) and made 360M the default. Full
    stack afterwards: median 1.1 s, llama-engine 276 MiB of 400, `p3 test` all checks
    passed.
  - **#8 disk:** a postdeploy hook (`01_prune.sh`) removes dangling images and build cache
    older than 7 days after each deploy; the 20 GB root volume is a manual step, described
    in the manual because it affects the whole environment, Project 1 included.
- PR #14 (#8 to #10) merged after CI passed (20 s and 41 s for the mock-stack smoke test).
  The measuring scripts stayed in the scratchpad; the numbers and the how-to are in the
  manual.
- All ten issues are closed; there are no open issues. Closed by merge: #1 to #10.
- This entry written and the log brought up to date (PR #15).
- Test requirements (PR #16, merged): `requirements-dev.txt` in both engines (pytest, and
  `onnx` for Laya), used by CI and `p3 unittest`; the inline installs are gone. `p3 unittest`
  passed all three suites (consumer 22, Laya 11, React 10) and CI passed (25 s and 46 s).
- Outstanding work listed again and opened as issues #17 to #24: the hooks and the 360M model
  untested on the real instance, the root volume, the model mirror, a manual note, an optional
  CI job with real models, and this log update.
- This update of the log: PR #25.

### 1 January 2027

- PR #25 merged after CI passed (27 s and 40 s): the log brought up to date with PR #16
  and issues #17 to #24. Issue #22 closed by it.
- Seven issues are open: #17 swap hook, #18 root volume, #19 the 360M model and #20 prune
  hook (all four need a real Elastic Beanstalk deploy), #21 model mirror, #23 manual note on
  running tests in containers, #24 optional CI job with the real models.
- This update of the log: PR #26.
- Low priority, #23 and #24 (PR #27):
  - **#23:** the manual explains why the tests run in containers (no prebuilt wheels for
    Python 3.15) and how to run them by hand; the test counts were corrected (43).
  - **#24:** `real-models.yml` loads the real models and sends one request through the full
    pipeline, weekly (Monday 05:00 UTC), by hand, and on a pull request that changes the
    file. Weekly, not per pull request, to save Actions minutes.
  - Merged after CI passed. The new job ran on its own pull request: 54 s, the real ONNX
    model classified the test question as "art" at 97.7%, and memory was llama-engine 149 MiB
    of 400, Laya 257 MiB of 550, consumer app 38 MiB of 150 (idle, after one request). Docker
    Desktop was off, so the workflow was not tried locally; CI is its only run so far.
- Closed by merge: #23 and #24. Five issues are open: #17 to #21, all waiting for the
  owner (a real Elastic Beanstalk deploy, the root volume and the model mirror).
- This update of the log: PR #28.

### 2 January 2027

- PR #28 merged after CI passed (37 s and 29 s): the log brought up to date with PR #27.
- Open issues checked: five, #17 to #21, none of low priority. Estimated time left:
  about 1 h 25 m for Claude and 2 h 20 m for the owner. #17 to #20 are one real Elastic
  Beanstalk deploy; #21 is the S3 or CloudFront mirror.
- This update of the log: PR #29.

## Open

- **For the owner:** set the root volume to 20 GB (manual, *Disk space*); measure on the
  t3.medium while Project 1 is busy; check the swap and prune hooks on the next Elastic Beanstalk deploy; set up the
  S3 or CloudFront mirror and fill `HF_ENDPOINT_FALLBACK` and `LLAMA_MODEL_URL_FALLBACK`
  if deploys should not depend on Hugging Face.
