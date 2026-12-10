# syntax=docker/dockerfile:1.7
# Multi-stage build: compile the React UI, then serve it and the API from one
# small, non-root Python image (same origin => no CORS in production).

# ---------- 1. Frontend build ----------
FROM node:22-alpine AS frontend
WORKDIR /build
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

# ---------- 2. Runtime ----------
FROM python:3.13-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    APP_ENV=production \
    ENABLE_DOCS=false \
    FRONTEND_DIST=/app/static \
    PORT=8080

WORKDIR /app
RUN groupadd --system app && useradd --system --gid app --no-create-home app

COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY backend/app ./app
COPY --from=frontend /build/dist ./static

USER app
EXPOSE 8080

# Cloud Run injects $PORT; uvicorn trusts its front-end proxy headers.
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*' --no-server-header"]
