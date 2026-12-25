# One image, two processes: `web` (API + built frontend) and `worker`.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DEFAULT_TIMEOUT=120
WORKDIR /app
# rasterio's wheel links against the system expat, which the slim image does not have.
RUN apt-get update && apt-get install -y --no-install-recommends libexpat1 && rm -rf /var/lib/apt/lists/*
COPY pyproject.toml ./
COPY src ./src
RUN pip install .
COPY policy ./policy
COPY regions ./regions
COPY --from=web /web/dist ./static
# The one folder the app writes to (IMAGERY_CACHE_DIR in .env.example); the rest of /app stays root's.
RUN useradd --system --no-create-home app && mkdir -p data/cache && chown -R app data
USER app
EXPOSE 8080
# Override the command for the worker process: python -m understory.worker
# A host that assigns the port sets PORT. exec: uvicorn gets SIGTERM, so it can stop the embedded worker.
CMD ["sh", "-c", "exec uvicorn understory.api.main:app --host 0.0.0.0 --port ${PORT:-8080}"]
