FROM node:22-alpine AS frontend-build

WORKDIR /frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ .
RUN npm run build

FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FASTEMBED_CACHE_PATH=/app/models

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt \
    && useradd --create-home appuser \
    && mkdir -p /app/models \
    && chown appuser:appuser /app/models

USER appuser

# Pre-download the embedding model as appuser so runtime is fast and never duplicates files via chown -R.
RUN python -c "from fastembed import TextEmbedding; TextEmbedding(model_name='sentence-transformers/all-MiniLM-L6-v2')"

COPY --chown=appuser:appuser *.py schema.sql ./
COPY --chown=appuser:appuser tests ./tests
COPY --from=frontend-build --chown=appuser:appuser /frontend/dist ./frontend/dist

CMD ["sh", "-c", "exec uvicorn api:app --host 0.0.0.0 --port ${PORT:-8000} --no-access-log"]
