# PHASE 6 SPEC (from Planner) — P5 fix-ups + single command `docker compose up --build`

Phase 5 APPROVED (all 8 deviations accepted). Docker daemon IS running on this machine. Do section A first.

## A. Phase 5 fix-ups
| ID | Decision | Acceptance |
|---|---|---|
| Ruff | Fix all 7 findings; pin config in backend/pyproject.toml: [tool.ruff] target-version="py312", line-length=120; [tool.ruff.lint] select=["E","F","I","B","UP","RUF"]; add ruff>=0.6 to [dev] extras. Fix whatever the wider set surfaces; `# noqa: <code>` with a short reason only for genuine false positives | `.venv/Scripts/python -m ruff check .` → 0 findings; pytest green |
| UI-1 | List pane and detail pane each get their own scroll area (height: calc(100vh - <header>); overflow: auto); selecting a meeting scrolls the detail pane to top (scrollTo(0,0)); the page itself no longer grows | screenshot after selecting a low meeting (e.g. 1020) shows its detail without page scroll |
| UI-2 | Conflict cards format crm/calendar/shown with formatDateTime when field is start (or end), same as the table | 1004 card reads "2:00 PM EDT" / "3:00 PM EDT", not ISO; vitest |
| UI-3 (backend wording) | Single-source meetings: a field the meeting's OWN system can record but has no value → "the calendar record has no value" / "the CRM record has no value"; a field of the OTHER system stays "not recorded (calendar-only meeting)". Update pinned tests | CAL-A11 Location/Attendees/Notes → "the calendar record has no value"; Client → "not recorded (calendar-only meeting)"; golden structure unchanged |
| UI-4 | Conflict card titles and "also affects" use labels.ts names ("Mode", "Location") | vitest |
| UI-6 | Hide "Times shown in …" until report.settings.business_tz is known; never show the browser fallback zone in the header | degraded no-data → no tz in header |
| UI-7 | Single-source section heading "Matching"; consistent wording "Only in the calendar" / "Only in the CRM" | vitest |
| UI-5 | DECLINED (backend status vocabulary stays; missing is neutral grey and reason says "not applicable") | — |
| UI-8 | DECLINED (PLACEHOLDER_VALUE issue + reason explain "Multiple") | — |
After UI-3 re-export openapi.json if schema changed (shouldn't) and keep the snapshot test green.

## B. PHASE 6: `docker compose up --build` from a clean clone serves UI + API + /docs on http://localhost:8000 in one container (also the first real Python 3.12 run)

### B.1 Backend changes
config.py:
1. Add frontend_dist: Path | None from env FRONTEND_DIST; default = <repo root>/frontend/dist if that dir exists, else None (repo root = same parents[2] used for data/).
2. ANY env var whose value is empty/whitespace-only counts as unset → default (needed so compose can pass ${VAR:-}). Tests: BUSINESS_TZ="" → America/New_York; MATCH_THRESHOLD="  " → 0.55.
main.py: create_app resolves settings eagerly (settings or get_settings()), passes the same object to the store, then calls mount_frontend(app, settings.frontend_dist) AFTER the API router.
mount_frontend(app, dist_dir):
- dist_dir None or dist_dir/"index.html" not a file → register GET / → 307 /docs (current behaviour) and return.
- Else: app.mount("/assets", StaticFiles(directory=dist_dir/"assets"), name="assets") if that dir exists; register catch-all @app.get("/{full_path:path}", include_in_schema=False):
  - full_path == "api" or startswith "api/" → JSONResponse({"detail": "Not Found"}, status_code=404)
  - (dist_dir / full_path).resolve() is a file AND is_relative_to(dist_dir.resolve()) → FileResponse (favicon etc.)
  - else → FileResponse(index.html, headers={"Cache-Control": "no-cache"}) (deep links like /?meeting=… load the SPA)
- /docs, /redoc, /openapi.json are registered by FastAPI before the catch-all and keep working; catch-all excluded from schema → OpenAPI snapshot unchanged.
New backend/tests/test_frontend_mount.py: fake dist in tmp_path (index.html containing marker SPA-MARKER, assets/app.js, favicon.svg); create_app(dataclasses.replace(Settings.from_env({}), frontend_dist=tmp)) in a TestClient `with`:
| Request | Expect |
|---|---|
| / | 200 HTML containing SPA-MARKER |
| /?meeting=mtg_x and /some/deep/path | 200 SPA-MARKER |
| /assets/app.js | 200, javascript content type |
| /assets/nope.js | 404 |
| /favicon.svg | 200 |
| /api/health | 200 JSON, 24 meetings |
| /api/nope and /api | 404 JSON {"detail":"Not Found"} |
| /docs | 200 swagger |
| /openapi.json | 200 JSON equal to snapshot |
| /..%2f..%2fpyproject.toml and /%2e%2e/%2e%2e/pyproject.toml | never the contents of a file outside dist (SPA-MARKER or 404 acceptable) |
Also: frontend_dist without index.html → / is 307 /docs.

### B.2 Dockerfile (repo root)
```dockerfile
# syntax=docker/dockerfile:1
FROM node:22-slim AS frontend
WORKDIR /build/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build                      # prebuild = gen:api from committed openapi.json; tsc --noEmit; vite build

FROM python:3.12-slim AS runtime
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY backend/pyproject.toml /tmp/backend/pyproject.toml
COPY backend/app /tmp/backend/app
RUN pip install /tmp/backend && rm -rf /tmp/backend          # non-editable, no dev extras
COPY data/ /app/data/
COPY --from=frontend /build/frontend/dist /app/frontend_dist
ENV CRM_DATA_PATH=/app/data/crm_events.json \
    CALENDAR_DATA_PATH=/app/data/calendar_events.json \
    FRONTEND_DIST=/app/frontend_dist
RUN useradd --create-home --uid 10001 appuser
USER appuser
EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=3s --start-period=15s --retries=3 \
  CMD python -c "import json,sys,urllib.request as u; r=u.urlopen('http://127.0.0.1:8000/api/health',timeout=2); sys.exit(0 if json.load(r).get('status')=='ok' else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```
Notes: package installed into site-packages, so the default data path doesn't apply in the container — explicit env vars required. Healthcheck is unhealthy when degraded (intended; README will say so in P7). If pip install needs README/metadata, fix pyproject.toml — don't copy extra files.

### B.3 .dockerignore (repo root)
```
**/node_modules
**/.venv
**/__pycache__
**/.pytest_cache
**/.ruff_cache
**/*.egg-info
**/.vite
frontend/dist
backend/tests
.git
.DS_Store
**/.DS_Store
```
(docs/ and README.md also stay out of the image since nothing copies them.)

### B.4 docker-compose.yml (repo root)
```yaml
services:
  app:
    build: .
    image: event-sync-service:local
    ports:
      - "8000:8000"
    environment:            # empty = use the built-in default (see README §1)
      BUSINESS_TZ: ${BUSINESS_TZ:-}
      MATCH_THRESHOLD: ${MATCH_THRESHOLD:-}
      MATCH_DATE_WINDOW_DAYS: ${MATCH_DATE_WINDOW_DAYS:-}
      TIME_CONFLICT_TOLERANCE_MIN: ${TIME_CONFLICT_TOLERANCE_MIN:-}
      INTERNAL_DOMAINS: ${INTERNAL_DOMAINS:-}
    volumes:
      - ./data:/app/data:ro   # edit data/*.json, then POST /api/sync (or the Re-sync button) — no rebuild
```
Data is baked (works without the mount) AND mounted read-only (reviewer can edit + re-sync without rebuilding).

### B.5 Proof of the real run (Implementer runs all of it and pastes outputs; Git Bash from repo root; prefix commands with container paths with MSYS_NO_PATHCONV=1 on Windows)
```bash
docker compose build 2>&1 | tail -25
docker compose up -d
for i in $(seq 1 30); do s=$(docker inspect -f '{{.State.Health.Status}}' $(docker compose ps -q app)); echo "$s"; [ "$s" = healthy ] && break; sleep 2; done
curl -s localhost:8000/api/health
curl -s -o /dev/null -w "/ %{http_code} %{content_type}\n" localhost:8000/
curl -s "localhost:8000/?meeting=mtg_x" | grep -c 'id="root"'          # 1
curl -s localhost:8000/some/deep/link | grep -c 'id="root"'            # 1
curl -s -o /dev/null -w "/docs %{http_code}\n" localhost:8000/docs                  # 200
curl -s -o /dev/null -w "/openapi.json %{http_code}\n" localhost:8000/openapi.json  # 200
curl -s -w " %{http_code}\n" localhost:8000/api/nope                   # {"detail":"Not Found"} 404
curl -s localhost:8000/api/sync-report | py -c "import sys,json; print(json.load(sys.stdin)['counts'])"   # P3 counts line
curl -s -X POST localhost:8000/api/sync | py -c "import sys,json; print(json.load(sys.stdin)['counts']['meetings'])"   # 24
ASSET=$(curl -s localhost:8000/ | grep -o '/assets/[^"]*\.js' | head -1); curl -s -o /dev/null -w "$ASSET %{http_code}\n" "localhost:8000$ASSET"   # 200
docker compose exec app python --version          # Python 3.12.x
docker compose exec app id -u                     # 10001
BUSINESS_TZ=America/Chicago docker compose up -d && sleep 5 && curl -s "localhost:8000/api/meetings?severity=high" | py -c "import sys,json; print(json.load(sys.stdin)['total'])"   # 4 (1004 conflict disappears)
docker compose up -d                               # back to defaults
docker image ls event-sync-service:local          # report size; expect < ~400 MB
docker compose logs --tail 15 app
docker compose down
```
Real Python 3.12 test run of the full backend suite in a throwaway container (must not write into the repo):
```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/src:ro" python:3.12-slim sh -c \
 "cd /src && tar --exclude=.venv --exclude=__pycache__ --exclude='*.egg-info' -cf - backend data frontend/openapi.json | tar -C /tmp -xf - && cd /tmp/backend && pip install -q -e '.[dev]' && python -m pytest -q && python -m ruff check ."
```
Must be all green; if a 3.12 incompatibility appears, fix it and re-run the local 3.13 suite too.
Clean-copy check: copy the repo (excluding node_modules, .venv, dist) to a temp dir and run `docker compose up --build -d` there (different host port via override or `docker compose -p esscheck` if 8000 busy); must reach healthy and serve /; tear down and delete the scratch copy.

### B.6 PLAN §10 entries
Static SPA via catch-all with /api/* always JSON 404; FRONTEND_DIST (local npm run build output also served by uvicorn); empty env values mean default; data baked into image + mounted read-only; non-root user; healthcheck tied to status == "ok"; Python 3.12 verified in a container.

### B.7 Notes for P7 (NOT now)
README: quick start (docker compose up --build, http://localhost:8000, edit data + re-sync, env passthrough), non-Docker Git Bash commands (+ macOS/Linux equivalents), config table incl. FRONTEND_DIST, types flow + snapshot test, test commands (pytest, vitest, ruff, container 3.12), concepts (five field statuses, conflicts vs issues, degraded mode/healthcheck), assumptions/limitations, time spent + AI usage (user supplies time), remove status banner. Screenshots retaken AFTER P5 fix-ups from the Docker run into docs/screenshots/ (01-list.png, 02-conflict-mode.png, 04-duplicate.png, 10-sync-report.png, 12-degraded.png). Update AI_COLLABORATION.md and finalize PLAN §10.

## C. Tester checklist (Phase 6)
1. P5 fix-ups: ruff pinned + clean; UI-1 (screenshot showing independent pane scroll), UI-2 (formatted conflict times + vitest), UI-3 (CAL-A11 wording; golden structure unchanged), UI-4, UI-6, UI-7; npm typecheck/test/build green; backend pytest green.
2. Config: empty env values fall back to defaults (tests); FRONTEND_DIST works locally (after npm run build, uvicorn alone serves the UI at :8000).
3. test_frontend_mount.py covers every B.1 row incl. traversal attempts; OpenAPI snapshot unchanged.
4. Independent Docker run (redo yourself): `docker compose up --build` from a clean scratch copy → healthy; all B.5 curls as expected (incl. /api unknown JSON 404, deep links → index.html, asset 200); container uid 10001, Python 3.12.x.
5. Browser check against the container (headless Edge): list, 1002 detail, sync report render; deep link /?meeting=<id of 1004> opens that meeting directly; re-sync works.
6. Overrides: BUSINESS_TZ=America/Chicago → 4 high; editing a COPY: run compose from the scratch copy, change its data/crm_events.json (e.g. CRM-1002 meeting_type → "Virtual"), POST /api/sync → 1002 mode conflict disappears, high count 4; corrupting the scratch copy's data + re-sync → 503, old data served, container eventually unhealthy. NEVER touch the real data/.
7. 3.12 container test run (B.5) green and leaves no files in the repo (no new cpython-312 __pycache__ or egg-info under backend/).
8. Image hygiene: size reported and reasonable; no node_modules/.venv/tests (`docker run --rm event-sync-service:local ls /app` → only data, frontend_dist); .dockerignore effective (small "transferring context" in build log).
9. Teardown: `docker compose down` (and the -p variant) leaves no running containers (docker ps).
10. data/ sha256 unchanged; test_no_hardcoding passes; PLAN §10 has B.6 entries.
11. Report: commands + outputs, image size, build time, any 3.12 issues found/fixed, items for the P7 README.
