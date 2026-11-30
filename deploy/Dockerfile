# syntax=docker/dockerfile:1
# Multi-stage build: Node builds the SPA, a slim Python image runs FastAPI and serves it.
# Build from the repository root:  docker build -f deploy/Dockerfile -t plague:latest .

FROM node:22-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS runtime
COPY --from=ghcr.io/astral-sh/uv:0.12 /uv /usr/local/bin/uv
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PLAGUE_HOST=0.0.0.0 \
    PLAGUE_PORT=8000 \
    PLAGUE_DATA_DIR=/data \
    PLAGUE_LOG_LEVEL=info
WORKDIR /app
# Runtime dependencies only (no dev or data-prep groups).
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY backend ./backend
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev
COPY data/bundle ./data/bundle
COPY --from=web /app/frontend/dist ./frontend/dist
RUN useradd --system --uid 10001 --home /app plague && mkdir -p /data && chown plague /data
USER plague
VOLUME ["/data"]
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=3s CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PLAGUE_PORT\"]}/api/health')" || exit 1
CMD ["/app/.venv/bin/python", "-m", "plague.main"]
