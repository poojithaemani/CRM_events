"""REST routes, all under ``/api``.

Routes only translate between HTTP and the store: filtering lives in ``app.api.filters`` and everything else in the
pipeline. Each route has an explicit ``operation_id``, which becomes the function name in the generated frontend
client. Routes are plain ``def``: FastAPI runs them in a thread pool, so a sync doesn't block other requests.

There is no CORS configuration on purpose: in development the Vite dev server proxies ``/api`` to this app, and in
Docker the UI is served by this app, so the browser only ever talks to one origin.
"""

from __future__ import annotations

import datetime as dt
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.exceptions import RequestValidationError

from app.api.filters import MeetingFilters, SourceFilter, filter_meetings
from app.api.schemas import ErrorDetail, Health, MeetingList, MeetingSummary
from app.models import CanonicalStatus, IssueCode, SyncReport, UnifiedMeeting
from app.store import MeetingStore, Snapshot, SyncFailed

router = APIRouter(prefix="/api")

_NO_DATA = "No successful sync yet"


def get_store(request: Request) -> MeetingStore:
    return request.app.state.store


Store = Annotated[MeetingStore, Depends(get_store)]


def _require_snapshot(store: MeetingStore) -> Snapshot:
    snapshot = store.snapshot
    if snapshot is None:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            f"No successful sync yet: {store.last_error or 'not run'}")
    return snapshot


@router.get("/health", response_model=Health, tags=["service"], summary="Service health", operation_id="health")
def health(store: Store) -> Health:
    snapshot = store.snapshot
    return Health(
        status="ok" if snapshot is not None and store.last_error is None else "degraded",
        meetings=len(snapshot.meetings) if snapshot else 0,
        last_sync_at=store.last_sync_at,
        last_error=store.last_error,
    )


@router.get("/meetings", response_model=MeetingList, tags=["meetings"], summary="List unified meetings",
            operation_id="listMeetings", responses={503: {"model": ErrorDetail, "description": _NO_DATA}})
def list_meetings(
    store: Store,
    source: Annotated[SourceFilter | None, Query(
        description="crm: CRM-only meetings; calendar: calendar-only; both: matched across sources")] = None,
    has_conflicts: Annotated[bool | None, Query(
        description="Meetings with (true) or without (false) conflicts")] = None,
    severity: Annotated[Literal["high", "low"] | None, Query(
        description="Meetings with at least one conflict of this severity")] = None,
    has_issues: Annotated[bool | None, Query(description="Meetings with (true) or without (false) data issues")] = None,
    issue_code: Annotated[IssueCode | None, Query(description="Meetings with at least one issue of this code")] = None,
    status_: Annotated[CanonicalStatus | None, Query(alias="status", description="Shown meeting status")] = None,
    date_from: Annotated[dt.date | None, Query(description="Earliest meeting date (inclusive)")] = None,
    date_to: Annotated[dt.date | None, Query(description="Latest meeting date (inclusive)")] = None,
    q: Annotated[str | None, Query(max_length=200, description=(
        "Case-insensitive text search over titles, notes, client, company, owner, location and attendees from "
        "both sources, plus meeting, record and duplicate ids"))] = None,
) -> MeetingList:
    """Meetings in date order. All given filters must match. Meetings without a date are excluded when a date
    bound is given."""
    if date_from and date_to and date_from > date_to:
        # Raised as a validation error so every 422 has FastAPI's documented shape (a list under "detail").
        raise RequestValidationError([{"type": "value_error", "loc": ("query", "date_to"),
                                       "msg": "date_to must be on or after date_from", "input": str(date_to)}])
    snapshot = _require_snapshot(store)
    filters = MeetingFilters(source=source, has_conflicts=has_conflicts, severity=severity,
                             has_issues=has_issues, issue_code=issue_code, status=status_, date_from=date_from,
                             date_to=date_to, q=q)
    items = [MeetingSummary.from_meeting(m) for m in filter_meetings(snapshot.meetings, filters)]
    return MeetingList(items=items, total=len(items))


@router.get("/meetings/{meeting_id}", response_model=UnifiedMeeting, tags=["meetings"],
            summary="One meeting with per-field sources, conflicts, issues and raw records",
            operation_id="getMeeting", responses={404: {"model": ErrorDetail, "description": "Unknown meeting id"},
                                                  503: {"model": ErrorDetail, "description": _NO_DATA}})
def get_meeting(meeting_id: str, store: Store) -> UnifiedMeeting:
    meeting = _require_snapshot(store).by_id.get(meeting_id)
    if meeting is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Meeting '{meeting_id}' not found")
    return meeting


@router.get("/sync-report", response_model=SyncReport, tags=["sync"], summary="Summary of the last successful sync",
            operation_id="getSyncReport", responses={503: {"model": ErrorDetail, "description": _NO_DATA}})
def get_sync_report(store: Store) -> SyncReport:
    return _require_snapshot(store).report


@router.post(
    "/sync",
    response_model=SyncReport,
    tags=["sync"],
    summary="Re-read both sources and reconcile",
    operation_id="runSync",
    responses={503: {"model": ErrorDetail, "description": "Sync failed (previous data, if any, still served)"}},
)
def run_sync(store: Store) -> SyncReport:
    try:
        return store.sync()
    except SyncFailed as exc:
        fallback = "The previous data is still being served." if store.snapshot else "No data is available yet."
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, f"Sync failed: {exc}. {fallback}") from exc
