# syntax=docker/dockerfile:1
# Single image: the API serves the built SPA from the same origin.

FROM node:22.12-alpine AS frontend
WORKDIR /src
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim AS backend-build
WORKDIR /src
COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install --no-cache-dir --prefix=/install .

FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    MD_ENVIRONMENT=production \
    MD_STATIC_DIR=/app/static \
    MD_WORKERS=2 \
    MD_FORWARDED_ALLOW_IPS=127.0.0.1
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home app
COPY --from=backend-build /install /usr/local
WORKDIR /app
COPY LICENSE THIRD_PARTY.md ./
COPY backend/alembic.ini ./
COPY backend/migrations ./migrations
COPY --from=frontend /src/dist ./static
USER app
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=2).status == 200 else 1)"
# Migrations are an explicit step: docker compose run --rm app alembic upgrade head
CMD exec uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000 \
    --workers "$MD_WORKERS" --proxy-headers --forwarded-allow-ips "$MD_FORWARDED_ALLOW_IPS" \
    --timeout-graceful-shutdown 10 --no-access-log
