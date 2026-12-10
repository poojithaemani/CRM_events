"""Pydantic models shared by the pipeline stages.

The flow is ``RawRecord`` (what an adapter read, untouched) -> ``NormalizedEvent`` (one shape for both sources, plus
the data-quality ``Issue`` list found while getting there). Later stages build the unified, API-facing models on top
of ``NormalizedEvent``.

``datetime`` is imported as a module (``dt``) because ``NormalizedEvent`` has a field called ``date``; annotating it
as ``date: date`` would make Pydantic resolve the annotation to the field's own default instead of the type.
"""

from __future__ import annotations

import datetime as dt
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

Source = Literal["crm", "calendar"]
Mode = Literal["virtual", "in_person", "unknown"]
CanonicalStatus = Literal["confirmed", "tentative", "cancelled", "unknown"]
Severity = Literal["info", "warning", "error"]


class IssueCode(StrEnum):
    """Data-quality findings about a single record. Each value equals its name so it reads well in JSON."""

    DATE_REPAIRED = "DATE_REPAIRED"            # date parsed with a documented fallback format
    DATE_UNPARSEABLE = "DATE_UNPARSEABLE"      # date/time present but not parseable
    TIMEZONE_EXPLICIT = "TIMEZONE_EXPLICIT"    # timestamp carried its own zone and was converted
    FORMAT_INCONSISTENT = "FORMAT_INCONSISTENT"  # parsed, but not in the source's usual format
    EMAIL_REPAIRED = "EMAIL_REPAIRED"          # obfuscated address such as name[at]domain fixed
    EMAIL_INVALID = "EMAIL_INVALID"            # not an address; kept as a display label
    PLACEHOLDER_VALUE = "PLACEHOLDER_VALUE"    # e.g. "Multiple" where a name belongs
    MISSING_FIELD = "MISSING_FIELD"            # null, empty string or empty list
    VALUE_UNRECOGNIZED = "VALUE_UNRECOGNIZED"  # outside the known vocabulary, or wrong JSON type
    ID_INVALID = "ID_INVALID"                  # source id missing or repeated; a synthetic id was assigned
    POSSIBLE_DUPLICATE = "POSSIBLE_DUPLICATE"  # same-source record superseded by another (raised by dedupe)


class Issue(BaseModel):
    """A data-quality finding about one source record (not a disagreement between sources)."""

    code: IssueCode
    severity: Severity = Field(description="error: the record can't be placed in time; warning: a value was "
                               "repaired or is unusable; info: worth knowing, nothing lost.")
    source: Source
    source_id: str = Field(description="The record the issue is about.")
    field: str | None = Field(description="The raw source field, e.g. 'meeting_date'; null for record-level issues.")
    message: str


class RawRecord(BaseModel):
    """One upstream record exactly as read, with a guaranteed-unique ``source_id``."""

    source: Source
    source_id: str
    #: Position in the source file (0-based); keeps provenance even for records without a usable id.
    index: int
    data: dict[str, Any]
    #: Set when the adapter had to invent or disambiguate ``source_id``.
    id_problem: Literal["missing", "duplicate"] | None = None


class NormalizedEvent(BaseModel):
    """A single source record in the common shape used for matching and merging."""

    source: Source
    source_id: str
    raw: dict[str, Any]

    title: str | None
    date: dt.date | None
    #: Timezone-aware, expressed in the business zone. ``None`` when the time of day is unknown.
    start: dt.datetime | None
    end: dt.datetime | None
    time_known: bool

    #: CRM relationship owner name, or Calendar organizer email.
    owner: str | None
    owner_key: str | None
    #: CRM only.
    client_name: str | None
    client_key: str | None
    company: str | None

    #: Calendar display list in source order (repaired emails and invalid labels); empty for CRM.
    attendees: list[str]
    #: Sorted, unique person keys (e.g. ``first.last``) of every identifiable participant.
    people: list[str]
    #: Sorted, unique person keys of participants outside the internal domains.
    external_people: list[str]
    #: Sorted, unique non-internal email domains (Calendar only).
    external_domains: list[str]
    is_internal: bool | None

    location: str | None
    meeting_link: str | None
    mode: Mode
    #: Raw CRM ``meeting_type``; ``None`` for Calendar.
    meeting_type: str | None

    status: CanonicalStatus
    #: Finer state hidden by the canonical status, e.g. ``"completed"`` for CRM ``Completed``.
    status_detail: str | None
    status_raw: str | None

    #: Calendar only; ``None`` for CRM.
    is_recurring: bool | None
    #: Timezone-aware, UTC.
    created_at: dt.datetime | None
    #: CRM ``notes`` / Calendar ``description``.
    notes: str | None

    issues: list[Issue] = Field(default_factory=list)


# ----------------------------------------------------------------------------------------------------------------------
# Reconciliation: dedupe (within one source) and match (across sources)
# ----------------------------------------------------------------------------------------------------------------------

class DuplicateGroup(BaseModel):
    """Records from one source judged to describe the same meeting. The primary is kept; the rest are superseded."""

    source: Source
    primary_id: str
    superseded_ids: list[str]  # sorted
    reasons: list[str]


class DedupeResult(BaseModel):
    primaries: list[NormalizedEvent]  # every record that is not superseded, sorted by date/time then id
    superseded: dict[str, list[NormalizedEvent]]  # primary_id -> its superseded records, sorted by id
    groups: list[DuplicateGroup]  # sorted by primary_id


class ScoreBreakdown(BaseModel):
    """Each matching signal in [0, 1], before weighting."""

    people: float
    company: float
    title: float
    time: float
    location: float


class MatchCandidate(BaseModel):
    """A scored CRM/Calendar pair, with the evidence behind each signal."""

    crm_id: str
    calendar_id: str
    score: float  # weighted total, rounded to 4 decimal places
    breakdown: ScoreBreakdown
    reasons: list[str]  # one per signal: people, company, title, time, location


class MatchResult(BaseModel):
    matches: list[MatchCandidate]  # accepted pairs, sorted by (crm_id, calendar_id)
    unmatched_crm: list[str]  # sorted
    unmatched_calendar: list[str]  # sorted
    candidates: list[MatchCandidate]  # every pair compared, best first: (-score, crm_id, calendar_id)


# ----------------------------------------------------------------------------------------------------------------------
# Unified output: one meeting per real-world meeting, with per-field provenance
# ----------------------------------------------------------------------------------------------------------------------

#: How the two sources relate on one field.
#: ``agree`` equal; ``compatible`` different but consistent (one more specific, different wording, synonyms);
#: ``conflict`` incompatible (see ``Conflict``); ``missing`` a source that can record the field has no value;
#: ``single_source`` only one source can have a value (a CRM-only or calendar-only field, or a one-source meeting).
FieldStatus = Literal["agree", "compatible", "conflict", "missing", "single_source"]
#: Datetimes are ISO-8601 strings with their UTC offset.
FieldScalar = str | bool | list[str] | None


class SourceValues(BaseModel):
    """One field's value in each source (null where that source has none)."""

    crm: FieldScalar
    calendar: FieldScalar


class FieldValue(BaseModel):
    """One field of a unified meeting: the value shown, where it came from, and how the sources compare."""

    value: FieldScalar = Field(description="The value shown for this field.")
    source: Source | None = Field(description="Source of the shown value; null when there is no value.")
    values: SourceValues = Field(
        description="Each source's own value (null where absent). "
        "Datetimes are ISO-8601 with offset; for start, a side whose time of day is unknown carries a bare date "
        "YYYY-MM-DD. For status these are the sources' raw words (e.g. 'Completed'), while value is canonical."
    )
    status: FieldStatus = Field(
        description="agree: equal; compatible: different but consistent; conflict: incompatible (see conflicts); "
        "missing: a source that could hold the value has none; single_source: only one source can have a value."
    )
    reason: str = Field(description="One plain-English sentence explaining the status.")


class MeetingFields(BaseModel):
    title: FieldValue
    start: FieldValue
    end: FieldValue
    client_name: FieldValue
    client_company: FieldValue
    owner: FieldValue
    mode: FieldValue
    location: FieldValue
    meeting_link: FieldValue
    attendees: FieldValue
    status: FieldValue
    notes: FieldValue
    is_recurring: FieldValue


class Conflict(BaseModel):
    """The two sources disagree about one field of the same meeting."""

    # related_fields has a default, but responses always include it: mark it required in the schema clients see.
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    field: str = Field(description="The field the sources disagree on, e.g. 'start', 'mode', 'status'.")
    related_fields: list[str] = Field(
        default_factory=list,
        description="Other fields whose difference this one disagreement explains (reported once, here).",
    )
    severity: Literal["high", "low"] = Field(
        description="high: could send someone to the wrong time, place or a cancelled meeting; low: wording or "
        "detail differs."
    )
    crm: str | None = Field(description="The CRM value, as display text.")
    calendar: str | None = Field(description="The calendar value, as display text.")
    shown: str | None = Field(description="The value the unified meeting shows.")
    newer_source: Source | None = Field(
        description="Which record was created more recently: a hint only, never used to pick the shown value. "
        "Null if either creation time is missing or they are equal."
    )
    message: str


class SourceRef(BaseModel):
    system: Source
    id: str
    created_at: dt.datetime | None
    raw: dict[str, Any]


class DuplicateRef(BaseModel):
    """A superseded same-source record, kept for display."""

    system: Source
    id: str
    primary_id: str
    reason: str
    created_at: dt.datetime | None
    raw: dict[str, Any]


class UnifiedMeeting(BaseModel):
    """One real-world meeting, reconciled from its CRM and/or calendar records."""

    id: str = Field(description="Stable id derived from the member record ids.")
    match_status: Literal["matched", "crm_only", "calendar_only"]
    confidence: float | None = Field(description="Match score in [0, 1]; null for single-source meetings.")
    match_reasons: list[str] = Field(description="One sentence per signal: people, company, title, time, location.")
    score_breakdown: ScoreBreakdown | None = Field(description="Each match signal in [0, 1], before weighting.")
    date: dt.date | None = Field(description="Shown date (business time zone); repeated from fields for sorting.")
    start: dt.datetime | None = Field(description="Shown start; same as fields.start when a time is known.")
    end: dt.datetime | None
    title: str | None
    status: CanonicalStatus = Field(description="Shown status (canonical); 'unknown' if neither source has one.")
    fields: MeetingFields = Field(description="Per-field values with their source and how the sources compare.")
    conflicts: list[Conflict] = Field(description="Where the two sources disagree, high severity first.")
    issues: list[Issue] = Field(description="Data-quality issues of the member and superseded records.")
    sources: list[SourceRef] = Field(description="Member records, CRM first, then calendar, with raw data.")
    duplicates: list[DuplicateRef] = Field(description="Superseded same-source duplicates, kept for display.")


class SyncCounts(BaseModel):
    crm_records: int = Field(description="Records read from the CRM source.")
    calendar_records: int = Field(description="Records read from the calendar source.")
    meetings: int = Field(description="Unified meetings produced.")
    matched: int = Field(description="Meetings found in both sources.")
    crm_only: int
    calendar_only: int
    superseded: int = Field(description="Same-source duplicates attached to another record's meeting.")
    conflicts_high: int
    conflicts_low: int
    issues: int = Field(description="Data-quality issues across all records.")


class SyncReport(BaseModel):
    generated_at: dt.datetime = Field(description="When this sync ran (UTC).")
    counts: SyncCounts
    unmatched_crm: list[str]
    unmatched_calendar: list[str]
    duplicate_groups: list[DuplicateGroup]
    issue_counts: dict[str, int]  # by issue code
    settings: dict[str, Any] = Field(description="Configuration in effect (data paths as file names only).")
    assumptions: list[str] = Field(description="Assumptions the reconciliation relies on, in plain English.")
