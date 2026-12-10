"""Normalize a CRM record into a ``NormalizedEvent``.

The CRM describes the business relationship: who the client is, which company, who owns it, and what kind of meeting
it is. It identifies people by *name*, stores the date and time separately with no zone, and has no end time.

What counts as a problem depends on the meeting type, so the type is read first: an ``Internal`` meeting has no
client by design, and a virtual meeting needn't have a location, so neither is reported as missing.
"""

from __future__ import annotations

import copy
import datetime as dt
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings
from app.models import IssueCode, NormalizedEvent, RawRecord
from app.normalize.common import (
    IssueCollector,
    extract_url,
    infer_mode_from_location,
    map_meeting_type,
    parse_date,
    parse_time,
    person_key_from_name,
    read_created_at,
    read_status,
    read_text,
    report_id_problem,
    to_business_tz,
)

ID_FIELD = "crm_id"


def normalize_crm(rec: RawRecord, settings: Settings) -> NormalizedEvent:
    data = rec.data
    tz = settings.tz
    issues = IssueCollector(rec.source, rec.source_id)
    report_id_problem(issues, ID_FIELD, rec.id_problem, data.get(ID_FIELD))

    # Meeting type first: it decides which empty fields are expected.
    meeting_type = read_text(data, "meeting_type", issues, missing=None)
    type_mode, is_internal, recognized = map_meeting_type(meeting_type) if meeting_type else (None, False, False)
    if meeting_type and not recognized:
        issues.add(IssueCode.VALUE_UNRECOGNIZED, "warning", "meeting_type",
                   f"meeting_type {meeting_type!r} is not in the known vocabulary; mode taken from location")
    internal: bool | None = is_internal if recognized else None

    title = read_text(data, "subject", issues, missing="warning")
    date = _read_date(data, issues)
    time = _read_time(data, issues)
    start = _combine(date, time, tz, issues)

    owner = read_text(data, "relationship_owner", issues, missing="warning", reject_placeholder=True)
    client_missing = None if internal else "warning"
    client_name = read_text(data, "client_name", issues, missing=client_missing, reject_placeholder=True)
    company = read_text(data, "client_company", issues, missing=client_missing, reject_placeholder=True)
    owner_key = person_key_from_name(owner)
    client_key = person_key_from_name(client_name)

    location = read_text(data, "location", issues, missing="warning" if type_mode == "in_person" else None,
                         reject_placeholder=True)
    status, status_detail, status_raw = read_status(data, issues)

    return NormalizedEvent(
        source=rec.source,
        source_id=rec.source_id,
        raw=copy.deepcopy(data),
        title=title,
        date=date,
        start=start,
        end=None,  # the CRM has no end time; not a data problem
        time_known=start is not None,
        owner=owner,
        owner_key=owner_key,
        client_name=client_name,
        client_key=client_key,
        company=company,
        attendees=[],
        people=sorted({k for k in (owner_key, client_key) if k}),
        external_people=[client_key] if client_key and not internal else [],
        external_domains=[],
        is_internal=internal,
        location=location,
        meeting_link=extract_url(location),
        mode=type_mode or infer_mode_from_location(location),
        meeting_type=meeting_type,
        status=status,
        status_detail=status_detail,
        status_raw=status_raw,
        is_recurring=None,
        created_at=read_created_at(data, issues, tz),
        notes=read_text(data, "notes", issues, missing="info"),
        issues=issues.issues,
    )


def _combine(date: dt.date | None, time: dt.time | None, tz: ZoneInfo, issues: IssueCollector) -> dt.datetime | None:
    """The meeting start as an aware datetime, or ``None`` if the date or time is unknown or out of range."""
    if date is None or time is None:
        return None
    start = to_business_tz(dt.datetime.combine(date, time), tz)
    if start is None:
        issues.add(IssueCode.DATE_UNPARSEABLE, "warning", "meeting_time",
                   f"{date.isoformat()} {time.strftime('%H:%M')} is outside the supported range; time unknown")
    return start


def _read_date(data: dict[str, Any], issues: IssueCollector) -> dt.date | None:
    text = read_text(data, "meeting_date", issues, missing="error")
    if text is None:
        return None
    date, fallback = parse_date(text)
    if date is None:
        issues.add(IssueCode.DATE_UNPARSEABLE, "error", "meeting_date",
                   f"meeting_date {text!r} matches no supported date format; the record cannot be scheduled")
    elif fallback:
        issues.add(IssueCode.DATE_REPAIRED, "warning", "meeting_date",
                   f"meeting_date {text!r} read as {date.isoformat()} using fallback format {fallback!r}")
    return date


def _read_time(data: dict[str, Any], issues: IssueCollector) -> dt.time | None:
    text = read_text(data, "meeting_time", issues, missing="warning")
    if text is None:
        return None
    time, canonical = parse_time(text)
    if time is None:
        issues.add(IssueCode.DATE_UNPARSEABLE, "warning", "meeting_time",
                   f"meeting_time {text!r} is not a time of day; time treated as unknown")
    elif not canonical:
        issues.add(IssueCode.FORMAT_INCONSISTENT, "info", "meeting_time",
                   f"meeting_time {text!r} is not in the usual HH:MM form; read as {time.strftime('%H:%M')}")
    return time
