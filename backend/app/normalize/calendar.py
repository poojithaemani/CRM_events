"""Normalize a Calendar record into a ``NormalizedEvent``.

The Calendar describes the logistics: exact start and end, who was invited (by *email*), where, and recurrence. It has
no notion of "client" or "company"; the matcher derives those from attendee keys and email domains, which is why this
module splits participants into internal and external using the configured internal domains.

Timestamps are mostly zone-less wall time in the business zone. A timestamp that does carry a zone is converted with
real zone rules and reported once per record, because it is inconsistent with the rest of the source.
"""

from __future__ import annotations

import copy
import datetime as dt
import re
from typing import Any
from zoneinfo import ZoneInfo

from app.config import Settings
from app.models import IssueCode, NormalizedEvent, RawRecord
from app.normalize.common import (
    IssueCollector,
    as_text,
    email_domain,
    extract_url,
    infer_mode_from_location,
    is_internal_domain,
    parse_datetime,
    person_key_from_email,
    read_created_at,
    read_status,
    read_text,
    repair_email,
    report_id_problem,
    report_missing,
    report_wrong_type,
)

ID_FIELD = "event_id"

#: Separators accepted when ``attendees`` arrives as one string instead of a list.
_ATTENDEE_SEPARATORS = re.compile(r"[,;]")

#: A participant as shown (repaired email, or the original text if it isn't an address) and whether it is an email.
Participant = tuple[str, bool]


def normalize_calendar(rec: RawRecord, settings: Settings) -> NormalizedEvent:
    data = rec.data
    tz = settings.tz
    issues = IssueCollector(rec.source, rec.source_id)
    report_id_problem(issues, ID_FIELD, rec.id_problem, data.get(ID_FIELD))

    start, end, date = _read_times(data, issues, tz)
    organizer = _read_organizer(data, issues)
    attendees = _read_attendees(data, issues)

    # Valid emails feed people and domains; a non-email label means someone unidentified attends.
    participants = ([organizer] if organizer else []) + attendees
    emails = [label for label, is_email in participants if is_email]
    has_unidentified = any(not is_email for _, is_email in participants)
    external_emails = [e for e in emails if not is_internal_domain(email_domain(e), settings.internal_domains)]
    # With no valid address at all there is no evidence either way.
    is_internal = (not external_emails and not has_unidentified) if emails else None

    location = read_text(data, "location", issues, missing="info", reject_placeholder=True)
    status, status_detail, status_raw = read_status(data, issues)

    return NormalizedEvent(
        source=rec.source,
        source_id=rec.source_id,
        raw=copy.deepcopy(data),
        title=read_text(data, "title", issues, missing="warning"),
        date=date,
        start=start,
        end=end,
        time_known=start is not None,
        owner=organizer[0] if organizer else None,
        owner_key=person_key_from_email(organizer[0]) if organizer and organizer[1] else None,
        client_name=None,
        client_key=None,
        company=None,
        attendees=[label for label, _ in attendees],
        people=sorted({person_key_from_email(e) for e in emails}),
        external_people=sorted({person_key_from_email(e) for e in external_emails}),
        external_domains=sorted({email_domain(e) for e in external_emails}),
        is_internal=is_internal,
        location=location,
        meeting_link=extract_url(location),
        mode=infer_mode_from_location(location),
        meeting_type=None,
        status=status,
        status_detail=status_detail,
        status_raw=status_raw,
        is_recurring=_read_recurring(data, issues),
        created_at=read_created_at(data, issues, tz),
        notes=read_text(data, "description", issues, missing="info"),
        issues=issues.issues,
    )


def _read_times(
    data: dict[str, Any], issues: IssueCollector, tz: ZoneInfo
) -> tuple[dt.datetime | None, dt.datetime | None, dt.date | None]:
    """Read ``start_time`` and ``end_time`` as ``(start, end, date)`` in the business zone.

    Only the start decides the meeting's date, so a bad start is an error while a bad end is a warning.
    """
    values: dict[str, dt.datetime | None] = {}
    date: dt.date | None = None
    zoned_fields: list[str] = []
    conversions: list[str] = []
    for field, missing, unparseable in (("start_time", "error", "error"), ("end_time", "info", "warning")):
        values[field] = None
        text = read_text(data, field, issues, missing=missing)
        if text is None:
            continue
        parsed = parse_datetime(text, tz)
        if parsed.date_only:
            issues.add(IssueCode.FORMAT_INCONSISTENT, "warning", field,
                       f"{field} {text!r} has a date but no time; time of day treated as unknown")
        elif parsed.value is None:
            issues.add(IssueCode.DATE_UNPARSEABLE, unparseable, field,
                       f"{field} {text!r} is not an ISO-8601 timestamp; ignored")
        elif not parsed.canonical:
            issues.add(IssueCode.FORMAT_INCONSISTENT, "info", field,
                       f"{field} {text!r} is valid ISO-8601 but not in the usual YYYY-MM-DDTHH:MM:SS form")
        if parsed.explicit_zone and parsed.value is not None:
            zoned_fields.append(field)
            conversions.append(f"{field} {text!r} -> {parsed.value.strftime('%Y-%m-%d %H:%M %Z')}")
        values[field] = parsed.value
        if field == "start_time":
            date = parsed.date

    if zoned_fields:  # one issue per record, however many of its timestamps carried a zone
        issues.add(IssueCode.TIMEZONE_EXPLICIT, "info", ",".join(zoned_fields),
                   f"explicit time zone converted to {tz.key}: " + "; ".join(conversions))
    return values["start_time"], values["end_time"], date


def _read_organizer(data: dict[str, Any], issues: IssueCollector) -> Participant | None:
    text = read_text(data, "organizer", issues, missing="warning")
    return _participant(text, "organizer", issues) if text else None


def _read_attendees(data: dict[str, Any], issues: IssueCollector) -> list[Participant]:
    """Read ``attendees`` (a list, or tolerated as a comma/semicolon separated string), in source order."""
    value = data.get("attendees")
    if isinstance(value, str):
        items: list[Any] = _ATTENDEE_SEPARATORS.split(value)
    elif isinstance(value, list):
        items = value
    elif value is None:
        items = []
    else:
        report_wrong_type(issues, "attendees", value, "a list of emails")
        return []

    participants: list[Participant] = []
    saw_wrong_type = False
    for item in items:
        text, wrong_type = as_text(item)
        if wrong_type:
            report_wrong_type(issues, "attendees", item, "an email")
            saw_wrong_type = True
        elif text:
            participants.append(_participant(text, "attendees", issues))
    if not participants and not saw_wrong_type:
        report_missing(issues, "attendees", "warning")
    return participants


def _participant(text: str, field: str, issues: IssueCollector) -> Participant:
    label, status = repair_email(text)
    if status == "repaired":
        issues.add(IssueCode.EMAIL_REPAIRED, "warning", field, f"{field} {text!r} repaired to {label!r}")
    elif status == "invalid":
        issues.add(IssueCode.EMAIL_INVALID, "warning", field,
                   f"{field} {text!r} is not an email address; kept as a label and not used to identify people")
    return label, status != "invalid"


def _read_recurring(data: dict[str, Any], issues: IssueCollector) -> bool | None:
    value = data.get("is_recurring")
    if value is None or isinstance(value, bool):
        return value
    report_wrong_type(issues, "is_recurring", value, "true or false")
    return None
