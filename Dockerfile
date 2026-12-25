# One image, two processes: `web` (API + built frontend) and `worker`.
FROM node:22-slim AS web
WORKDIR /web
COPY web/package*.json ./
RUN npm ci
COPY web/ ./
RUN npm run build

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
COPY pyproject.toml ./
COPY src ./src
RUN pip install .
COPY policy ./policy
COPY regions ./regions
COPY --from=web /web/dist ./static
RUN useradd --system --no-create-home app
USER app
EXPOSE 8080
# Override the command for the worker process: python -m understory.worker
CMD ["uvicorn", "understory.api.main:app", "--host", "0.0.0.0", "--port", "8080"]
