"""Meeting list filtering, kept free of HTTP so it can be tested directly."""

from __future__ import annotations

import datetime as dt
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from app.models import CanonicalStatus, IssueCode, UnifiedMeeting

SourceFilter = Literal["crm", "calendar", "both"]

#: ``source`` filter value -> the meeting match status it selects.
_SOURCE_TO_STATUS = {"crm": "crm_only", "calendar": "calendar_only", "both": "matched"}

#: Fields whose values (from both sources) are searched by ``q``.
_SEARCHED_FIELDS = ("title", "notes", "client_name", "client_company", "owner", "location", "attendees")


@dataclass(frozen=True)
class MeetingFilters:
    """All list filters; ``None`` means "don't filter on this". Every given filter must hold (AND)."""

    source: SourceFilter | None = None
    has_conflicts: bool | None = None
    severity: Literal["high", "low"] | None = None
    has_issues: bool | None = None
    issue_code: IssueCode | None = None
    status: CanonicalStatus | None = None
    date_from: dt.date | None = None
    date_to: dt.date | None = None
    q: str | None = None

    def __post_init__(self) -> None:
        if self.date_from and self.date_to and self.date_from > self.date_to:
            raise ValueError(f"date_from ({self.date_from}) is after date_to ({self.date_to})")


def filter_meetings(meetings: Iterable[UnifiedMeeting], filters: MeetingFilters) -> list[UnifiedMeeting]:
    """The meetings matching every filter, in their original order."""
    query = (filters.q or "").strip().casefold()
    return [m for m in meetings if _matches(m, filters, query)]


def _matches(m: UnifiedMeeting, f: MeetingFilters, query: str) -> bool:
    if f.source is not None and m.match_status != _SOURCE_TO_STATUS[f.source]:
        return False
    if f.has_conflicts is not None and bool(m.conflicts) != f.has_conflicts:
        return False
    if f.severity is not None and all(c.severity != f.severity for c in m.conflicts):
        return False
    if f.has_issues is not None and bool(m.issues) != f.has_issues:
        return False
    if f.issue_code is not None and all(i.code != f.issue_code for i in m.issues):
        return False
    if f.status is not None and m.status != f.status:
        return False
    if f.date_from is not None or f.date_to is not None:
        if m.date is None:  # a meeting without a date is in no date range
            return False
        if (f.date_from and m.date < f.date_from) or (f.date_to and m.date > f.date_to):
            return False
    return not query or query in _search_text(m)


def _search_text(m: UnifiedMeeting) -> str:
    """Everything ``q`` searches, lowercased and joined: both sources' values of the text fields, attendees, the
    meeting id, and the ids of its source records and duplicates."""
    parts: list[str] = [m.id, *(s.id for s in m.sources), *(d.id for d in m.duplicates)]
    for name in _SEARCHED_FIELDS:
        values = getattr(m.fields, name).values
        for value in (values.crm, values.calendar):
            if isinstance(value, list):
                parts.extend(value)
            elif isinstance(value, str):
                parts.append(value)
    return "\n".join(parts).casefold()
