# Laya AI engine ("laya-serve"): FastAPI + ModernBERT zero-shot on onnxruntime (CPU, int8).
# No PyTorch / transformers in the image -> small image, low RAM (fits the 550M limit).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    LAYA_MODEL_DIR=/models

WORKDIR /srv
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY app ./app

RUN useradd --create-home --uid 10001 laya && mkdir -p /models && chown laya:laya /models
USER laya

EXPOSE 8000
# Model download on first boot can take a few minutes -> generous start period.
HEALTHCHECK --interval=30s --timeout=5s --start-period=600s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://localhost:8000/health', timeout=4).status==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--no-access-log"]
