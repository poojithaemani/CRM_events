"""FastAPI application: ``create_app()`` builds it, ``app`` is the instance uvicorn serves.

Development server (from ``backend/``)::

    uvicorn app.main:app --reload        # then open http://localhost:8000/docs

After ``npm run build`` in ``frontend/`` (or with ``FRONTEND_DIST`` set) the same server also serves the UI at ``/``.

The first sync runs at startup. If it fails (for example, a source file is missing), the app still starts in a
degraded state: ``/api/health`` explains the problem and ``POST /api/sync`` can retry once it is fixed. A crash loop
would hide the cause.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from app.api.routes import router
from app.config import Settings, get_settings
from app.store import MeetingStore, SyncFailed

logger = logging.getLogger(__name__)


def mount_frontend(app: FastAPI, dist_dir: Path | None) -> None:
    """Serve the built React app from ``dist_dir`` at every path the API and its documentation don't use.

    Call it after the API router is included: routes match in order, so ``/api/...``, ``/docs``, ``/redoc`` and
    ``/openapi.json`` are never shadowed. Unknown ``/api/...`` paths stay JSON 404s rather than becoming the HTML
    page. Any other path gets ``index.html``, so deep links such as ``/?meeting=<id>`` load the app. Without a build,
    ``/`` redirects to ``/docs`` instead.
    """
    index = dist_dir / "index.html" if dist_dir is not None else None
    if dist_dir is None or index is None or not index.is_file():

        @app.get("/", include_in_schema=False)
        def root() -> RedirectResponse:
            return RedirectResponse("/docs")

        return

    root_dir = dist_dir.resolve()
    if (root_dir / "assets").is_dir():
        # Vite fingerprints these file names, so they can be cached; a missing asset is a plain 404.
        app.mount("/assets", StaticFiles(directory=root_dir / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> Response:
        if full_path == "api" or full_path.startswith("api/"):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        candidate = (root_dir / full_path).resolve()
        # resolve() collapses "..", so a path that escapes the build directory falls through to index.html.
        if full_path and candidate.is_file() and candidate.is_relative_to(root_dir):
            return FileResponse(candidate)
        return FileResponse(root_dir / "index.html", headers={"Cache-Control": "no-cache"})


def create_app(settings: Settings | None = None, *, sync_on_startup: bool = True) -> FastAPI:
    """Build the application. Tests pass their own ``settings``; production reads them from the environment."""
    resolved = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = MeetingStore(resolved)
        app.state.settings = resolved
        app.state.store = store
        if sync_on_startup:
            try:
                store.sync()
            except SyncFailed:
                logger.warning("starting without data; see /api/health")
        yield

    app = FastAPI(
        title="Event Sync Service",
        description="Reconciles meeting records from a CRM and a calendar into one list, showing which source each "
        "value came from and where the sources disagree.",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(router)
    mount_frontend(app, resolved.frontend_dist)
    return app


app = create_app()
