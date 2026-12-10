"""Response models that exist only for the API (the domain models live in ``app.models``).

The list endpoint returns a compact ``MeetingSummary`` per meeting (no per-field provenance, no raw records), so the
list stays small; the detail endpoint returns the full ``UnifiedMeeting``.
"""

from __future__ import annotations

import datetime as dt
from typing import Literal

from pydantic import BaseModel, Field

from app.models import CanonicalStatus, Mode, Source, UnifiedMeeting


class ErrorDetail(BaseModel):
    """Error body for 404 and 503 responses."""

    detail: str


class SourceKey(BaseModel):
    """A source record by system and id."""

    system: Source
    id: str


class MeetingSummary(BaseModel):
    """One row of the meeting list: the shown values plus counts of conflicts, issues and duplicates."""

    id: str = Field(description="Stable meeting id; use it with GET /api/meetings/{meeting_id}.")
    match_status: Literal["matched", "crm_only", "calendar_only"]
    date: dt.date | None
    start: dt.datetime | None = Field(description="Shown start, ISO-8601 in the business time zone.")
    end: dt.datetime | None
    title: str | None
    status: CanonicalStatus
    client_name: str | None
    client_company: str | None
    owner: str | None
    mode: Mode | None
    location: str | None
    confidence: float | None = Field(description="Match score in [0, 1]; null for single-source meetings.")
    conflict_count: int
    max_severity: Literal["high", "low"] | None = Field(description="Highest conflict severity; null if none.")
    issue_count: int = Field(description="Data-quality issues across the meeting's records, duplicates included.")
    duplicate_count: int = Field(description="Superseded same-source duplicates attached to this meeting.")
    sources: list[SourceKey] = Field(description="Member records: CRM first, then calendar.")

    @classmethod
    def from_meeting(cls, m: UnifiedMeeting) -> MeetingSummary:
        f = m.fields
        severities = {c.severity for c in m.conflicts}

        def text(value: object) -> str | None:
            return value if isinstance(value, str) else None

        return cls(
            id=m.id,
            match_status=m.match_status,
            date=m.date,
            start=m.start,
            end=m.end,
            title=m.title,
            status=m.status,
            client_name=text(f.client_name.value),
            client_company=text(f.client_company.value),
            owner=text(f.owner.value),
            mode=text(f.mode.value),  # type: ignore[arg-type]  # validated by the Mode literal
            location=text(f.location.value),
            confidence=m.confidence,
            conflict_count=len(m.conflicts),
            max_severity="high" if "high" in severities else "low" if severities else None,
            issue_count=len(m.issues),
            duplicate_count=len(m.duplicates),
            sources=[SourceKey(system=s.system, id=s.id) for s in m.sources],
        )


class MeetingList(BaseModel):
    items: list[MeetingSummary]
    total: int = Field(description="Number of meetings after filtering.")


class Health(BaseModel):
    """Service health. ``degraded`` means there is no data yet, or the last sync failed (older data is served)."""

    status: Literal["ok", "degraded"]
    meetings: int = Field(description="Meetings currently served; 0 before the first successful sync.")
    last_sync_at: dt.datetime | None = Field(description="When the served data was produced (UTC).")
    last_error: str | None = Field(description="Why the most recent sync failed; null if it succeeded.")
