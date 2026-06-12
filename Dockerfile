# VIS — main FastAPI service (STT → LLM → TTS + WhatsApp webhook).
#
# Config comes from environment variables (see .env.example). The image
# defaults to ENV=production, which refuses to boot unless API_KEY (and
# META_APP_SECRET, when WhatsApp is configured) are set.
FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ app/

RUN useradd --create-home vis
USER vis

ENV ENV=production
EXPOSE 8080

# Single worker per container: the in-memory stores are process-local.
# Scale with replicas + REDIS_URL, not --workers.
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--proxy-headers"]
