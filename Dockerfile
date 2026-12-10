# syntax=docker/dockerfile:1
# One image serves the UI, the API and its docs on port 8000:  docker compose up --build

# --- Stage 1: build the React app ------------------------------------------------------------------------------------
FROM node:22-slim AS frontend
WORKDIR /build/frontend
# Dependencies first, so editing the source doesn't invalidate the npm ci layer.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
# prebuild generates the API types from the committed openapi.json; build type-checks, then bundles into dist/.
RUN npm run build

# --- Stage 2: the Python service -------------------------------------------------------------------------------------
FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# A regular (non-editable) install without the dev extras; the sources are not kept beside it.
COPY backend/pyproject.toml /tmp/backend/pyproject.toml
COPY backend/app /tmp/backend/app
RUN pip install /tmp/backend && rm -rf /tmp/backend

# The provided data is baked in so the image works on its own; compose also mounts ./data over it, read-only.
COPY data/ /app/data/
COPY --from=frontend /build/frontend/dist /app/frontend_dist

# The package lives in site-packages, so the repo-relative defaults don't apply: name every path explicitly.
ENV CRM_DATA_PATH=/app/data/crm_events.json \
    CALENDAR_DATA_PATH=/app/data/calendar_events.json \
    FRONTEND_DIST=/app/frontend_dist

RUN useradd --create-home --uid 10001 appuser
USER appuser

EXPOSE 8000
# Healthy only while the last sync succeeded: a degraded service (still serving old data) reports unhealthy.
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "import json,sys,urllib.request as u; r=u.urlopen('http://127.0.0.1:8000/api/health',timeout=2); sys.exit(0 if json.load(r).get('status')=='ok' else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
