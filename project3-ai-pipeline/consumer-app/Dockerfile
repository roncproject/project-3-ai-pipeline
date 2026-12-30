# AI Consumer App: FastAPI orchestrator + embedded React dashboard.
#
# Stage 1 builds the React UI with Node (only at build time; Node is NOT in the final image).
# Stage 2 is the small Python runtime (~50-70 MB RSS, limit 150M) that serves the UI and the API.

# ---------------------------------------------------------------- stage 1: React build
FROM node:22-alpine AS ui
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
# Set --build-arg UI_TESTS=1 to run the UI unit tests as part of the image build.
ARG UI_TESTS=0
RUN if [ "$UI_TESTS" = "1" ]; then npm test; fi
# vite.config.js writes to ../app/static/ui  ->  /build/app/static/ui
RUN npm run build

# ---------------------------------------------------------------- stage 2: runtime
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app
COPY --from=ui /build/app/static/ui ./app/static/ui

RUN useradd --create-home --uid 10001 consumer \
    && mkdir /data && chown consumer /data   # job database volume (JOB_DB_PATH)
USER consumer

EXPOSE 8088
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8088/health', timeout=4).status==200 else 1)"

# --proxy-headers off: the client IP comes from CF-Connecting-IP only when explicitly trusted.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8088", "--workers", "1", "--no-server-header"]
