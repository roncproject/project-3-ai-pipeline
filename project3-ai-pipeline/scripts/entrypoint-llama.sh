#!/bin/sh
# =============================================================================
# Project 3 - SmolLM engine boot script (runs inside the llama.cpp server image)
#
# 1. Fetch phase : downloads the GGUF weights from the Hugging Face CDN on first
#                  boot (no Git LFS needed). Weights are cached in /models, which
#                  is a named Docker volume, so later restarts/deploys skip this.
# 2. Handoff     : exec's llama-server with CPU/RAM-friendly settings for t3.medium.
#
# Every setting can be overridden through environment variables (see compose file).
# =============================================================================
set -eu

MODEL_DIR="${MODEL_DIR:-/models}"
MODEL_FILE="${MODEL_FILE:-SmolLM2-360M-Instruct-Q4_K_M.gguf}"
MODEL_URL="${MODEL_URL:-https://huggingface.co/bartowski/SmolLM2-360M-Instruct-GGUF/resolve/7be6f65f1db715fe5dc5a4634c0d459b4eed42ec/SmolLM2-360M-Instruct-Q4_K_M.gguf}"
MODEL_PATH="$MODEL_DIR/$MODEL_FILE"

LLAMA_CTX="${LLAMA_CTX:-2048}"
LLAMA_THREADS="${LLAMA_THREADS:-2}"
LLAMA_PARALLEL="${LLAMA_PARALLEL:-1}"
LLAMA_PORT="${LLAMA_PORT:-8080}"

# Binary location changed upstream over time; find whichever exists.
LLAMA_BIN=""
for candidate in /app/llama-server /llama-server /llama.cpp/server /usr/local/bin/llama-server; do
    if [ -x "$candidate" ]; then LLAMA_BIN="$candidate"; break; fi
done
if [ -z "$LLAMA_BIN" ]; then
    LLAMA_BIN="$(command -v llama-server || true)"
fi
if [ -z "$LLAMA_BIN" ]; then
    echo "[llama-engine] FATAL: llama-server binary not found in image" >&2
    exit 1
fi

# ---- 1. Fetch phase ---------------------------------------------------------
mkdir -p "$MODEL_DIR"
if [ -s "$MODEL_PATH" ]; then
    echo "[llama-engine] Cached model weights found at $MODEL_PATH - skipping download."
else
    echo "[llama-engine] Model weights missing. Downloading from: $MODEL_URL"
    TMP_PATH="$MODEL_PATH.part"
    AUTH_HEADER=""
    if [ -n "${HF_TOKEN:-}" ]; then AUTH_HEADER="Authorization: Bearer $HF_TOKEN"; fi
    # --fail: never save an HTML error page as a "model"; retries survive flaky links.
    # Download to a .part file and rename, so an interrupted download is never used.
    # MODEL_URL_FALLBACK (e.g. an S3/CloudFront mirror) is tried if the primary fails.
    fetch() {
        if [ -n "$AUTH_HEADER" ] && [ "$1" = "$MODEL_URL" ]; then
            curl --fail --location --retry 5 --retry-delay 5 --connect-timeout 30 \
                 -H "$AUTH_HEADER" -o "$TMP_PATH" "$1"
        else
            curl --fail --location --retry 5 --retry-delay 5 --connect-timeout 30 \
                 -o "$TMP_PATH" "$1"
        fi
    }
    if ! fetch "$MODEL_URL"; then
        if [ -n "${MODEL_URL_FALLBACK:-}" ]; then
            echo "[llama-engine] Primary download failed - trying fallback: $MODEL_URL_FALLBACK"
            fetch "$MODEL_URL_FALLBACK"
        else
            echo "[llama-engine] FATAL: download failed and MODEL_URL_FALLBACK is not set" >&2
            exit 1
        fi
    fi
    mv "$TMP_PATH" "$MODEL_PATH"
    echo "[llama-engine] Download complete ($(du -h "$MODEL_PATH" | cut -f1))."
fi

# ---- 2. Server handoff ------------------------------------------------------
echo "[llama-engine] Starting $LLAMA_BIN (ctx=$LLAMA_CTX threads=$LLAMA_THREADS parallel=$LLAMA_PARALLEL)"
exec "$LLAMA_BIN" \
    -m "$MODEL_PATH" \
    --host 0.0.0.0 \
    --port "$LLAMA_PORT" \
    -c "$LLAMA_CTX" \
    -t "$LLAMA_THREADS" \
    -np "$LLAMA_PARALLEL" \
    "$@"
