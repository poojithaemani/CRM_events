"""The reconciliation pipeline: normalized records in, unified meetings and a sync report out.

``reconcile`` is pure (same input, same output; the clock is injected), so it is what the tests exercise.
``run_pipeline`` is the only function that does I/O: it reads the sources through their adapters and normalizes.

Steps: dedupe each source -> match primaries across sources -> one meeting per match and per unmatched primary ->
attach superseded duplicates to their primary's meeting. Every input record ends up in exactly one meeting, either as
a source or as a duplicate; this is checked on every run, because a silently dropped record is the worst failure mode
of a sync service.
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections import Counter

from app.config import Settings
from app.ingest.adapters import calendar_adapter, crm_adapter
from app.models import (
    DuplicateGroup,
    DuplicateRef,
    Issue,
    IssueCode,
    MatchCandidate,
    NormalizedEvent,
    SourceRef,
    SyncCounts,
    SyncReport,
    UnifiedMeeting,
)
from app.normalize import normalize_all
from app.reconcile.common import MIN_UTC
from app.reconcile.dedupe import dedupe
from app.reconcile.matcher import match
from app.reconcile.merge import merge_fields


def meeting_id(member_ids: list[str]) -> str:
    """A stable id from the meeting's member records (``"<source>:<id>"``), independent of their order.

    Only primaries count, so a superseded duplicate appearing or disappearing doesn't change the id; the source
    prefix keeps a CRM and a Calendar record that happen to share an id from colliding.
    """
    digest = hashlib.sha1("|".join(sorted(member_ids)).encode("utf-8")).hexdigest()
    return f"mtg_{digest[:10]}"


def merge_matched(crm: NormalizedEvent, cal: NormalizedEvent, cand: MatchCandidate,
                  superseded: list[NormalizedEvent], settings: Settings) -> UnifiedMeeting:
    meeting = _assemble(crm, cal, superseded, settings)
    return meeting.model_copy(update={"confidence": cand.score, "match_reasons": cand.reasons,
                                      "score_breakdown": cand.breakdown})


def merge_single(event: NormalizedEvent, superseded: list[NormalizedEvent], settings: Settings) -> UnifiedMeeting:
    if event.source == "crm":
        return _assemble(event, None, superseded, settings)
    return _assemble(None, event, superseded, settings)


def _assemble(crm: NormalizedEvent | None, cal: NormalizedEvent | None, superseded: list[NormalizedEvent],
              settings: Settings) -> UnifiedMeeting:
    members = [e for e in (crm, cal) if e is not None]
    fields, conflicts = merge_fields(crm, cal, settings)
    shown_start = (cal.start if cal and cal.start else None) or (crm.start if crm else None)
    shown_end = cal.end if cal else None
    date = (shown_start.date() if shown_start else None) or (crm.date if crm else None) or (cal.date if cal else None)
    issues = [i for e in [*members, *superseded] for i in e.issues]
    primary_ids = {e.source: e.source_id for e in members}  # a duplicate's primary is the member from its source
    return UnifiedMeeting(
        id=meeting_id([f"{e.source}:{e.source_id}" for e in members]),
        match_status="matched" if crm and cal else "crm_only" if crm else "calendar_only",
        confidence=None,
        match_reasons=[],
        score_breakdown=None,
        date=date,
        start=shown_start,
        end=shown_end,
        title=fields.title.value if isinstance(fields.title.value, str) else None,
        status=fields.status.value or "unknown",
        fields=fields,
        conflicts=conflicts,
        issues=sorted(issues, key=_issue_key),
        sources=[SourceRef(system=e.source, id=e.source_id, created_at=e.created_at, raw=e.raw) for e in members],
        duplicates=[_duplicate_ref(e, primary_ids[e.source]) for e in sorted(superseded, key=lambda e: e.source_id)],
    )


def _issue_key(issue: Issue) -> tuple[str, str, str, str]:
    return issue.source, issue.source_id, issue.code.value, issue.field or ""


def _duplicate_ref(event: NormalizedEvent, primary_id: str) -> DuplicateRef:
    note = next(i for i in reversed(event.issues) if i.code == IssueCode.POSSIBLE_DUPLICATE)
    return DuplicateRef(system=event.source, id=event.source_id, primary_id=primary_id, reason=note.message,
                        created_at=event.created_at, raw=event.raw)


def _meeting_sort_key(m: UnifiedMeeting) -> tuple[bool, dt.date, bool, dt.datetime, str]:
    return (m.date is None, m.date or dt.date.min, m.start is None,
            m.start.astimezone(dt.UTC) if m.start else MIN_UTC, m.id)


def reconcile(crm_events: list[NormalizedEvent], cal_events: list[NormalizedEvent], settings: Settings,
              now: dt.datetime | None = None) -> tuple[list[UnifiedMeeting], SyncReport]:
    """Reconcile normalized records into sorted unified meetings plus a report. Pure: inputs are not modified, and
    ``now`` (default: the current UTC time) only sets ``generated_at``."""
    crm_d, cal_d = dedupe(crm_events), dedupe(cal_events)
    result = match(crm_d.primaries, cal_d.primaries, settings)
    superseded = {("crm", k): v for k, v in crm_d.superseded.items()}
    superseded |= {("calendar", k): v for k, v in cal_d.superseded.items()}
    by_id = {(e.source, e.source_id): e for e in [*crm_d.primaries, *cal_d.primaries]}

    meetings: list[UnifiedMeeting] = []
    for cand in result.matches:
        crm, cal = by_id[("crm", cand.crm_id)], by_id[("calendar", cand.calendar_id)]
        extra = superseded.get(("crm", crm.source_id), []) + superseded.get(("calendar", cal.source_id), [])
        meetings.append(merge_matched(crm, cal, cand, extra, settings))
    for source, ids in (("crm", result.unmatched_crm), ("calendar", result.unmatched_calendar)):
        for source_id in ids:
            key = (source, source_id)
            meetings.append(merge_single(by_id[key], superseded.get(key, []), settings))
    meetings.sort(key=_meeting_sort_key)

    report = _report(meetings, crm_events, cal_events, result.unmatched_crm, result.unmatched_calendar,
                     [*crm_d.groups, *cal_d.groups], settings, now or dt.datetime.now(dt.UTC))
    _check_invariants(meetings, report, crm_events, cal_events)
    return meetings, report


def _report(meetings: list[UnifiedMeeting], crm_events: list[NormalizedEvent], cal_events: list[NormalizedEvent],
            unmatched_crm: list[str], unmatched_cal: list[str], groups: list[DuplicateGroup], settings: Settings,
            now: dt.datetime) -> SyncReport:
    statuses = Counter(m.match_status for m in meetings)
    severities = Counter(c.severity for m in meetings for c in m.conflicts)
    issue_counts = Counter(i.code.value for m in meetings for i in m.issues)
    return SyncReport(
        generated_at=now.astimezone(dt.UTC),
        counts=SyncCounts(
            crm_records=len(crm_events),
            calendar_records=len(cal_events),
            meetings=len(meetings),
            matched=statuses["matched"],
            crm_only=statuses["crm_only"],
            calendar_only=statuses["calendar_only"],
            superseded=sum(len(m.duplicates) for m in meetings),
            conflicts_high=severities["high"],
            conflicts_low=severities["low"],
            issues=sum(issue_counts.values()),
        ),
        unmatched_crm=unmatched_crm,
        unmatched_calendar=unmatched_cal,
        duplicate_groups=sorted(groups, key=lambda g: (g.source, g.primary_id)),
        issue_counts=dict(sorted(issue_counts.items())),
        settings={
            "business_tz": settings.business_tz,
            "match_threshold": settings.match_threshold,
            "match_date_window_days": settings.match_date_window_days,
            "time_conflict_tolerance_min": settings.time_conflict_tolerance_min,
            "internal_domains": list(settings.internal_domains),
            # File names only: full paths reveal the server's directory layout to API clients.
            "crm_data_path": settings.crm_data_path.name,
            "calendar_data_path": settings.calendar_data_path.name,
        },
        assumptions=[
            f"Times without a time zone are read as {settings.business_tz} wall time.",
            (
                "Shown values: the CRM for client, company, owner, title and notes; the calendar for times, place, "
                "link and attendees; a cancellation in either source wins."
            ),
            "created_at is a creation time, not a last-modified time: it is shown as a hint on conflicts only.",
            "Free-text notes are shown as written and never parsed for instructions such as reschedules.",
            "Recurring events are not expanded: each record is one occurrence.",
        ],
    )


def _check_invariants(meetings: list[UnifiedMeeting], report: SyncReport, crm_events: list[NormalizedEvent],
                      cal_events: list[NormalizedEvent]) -> None:
    """Fail loudly on a reconciliation bug rather than serve a result that lost or duplicated a record."""
    seen = Counter((ref.system, ref.id) for m in meetings for ref in [*m.sources, *m.duplicates])
    expected = Counter((e.source, e.source_id) for e in [*crm_events, *cal_events])
    if seen != expected:
        diff = sorted((expected - seen) + (seen - expected))
        raise RuntimeError(f"records lost or duplicated during reconciliation: {diff}")
    if len({m.id for m in meetings}) != len(meetings):
        raise RuntimeError("meeting ids are not unique")
    if report.counts.issues != sum(len(m.issues) for m in meetings):
        raise RuntimeError("issue count does not match the meetings")


def run_pipeline(settings: Settings, now: dt.datetime | None = None) -> tuple[list[UnifiedMeeting], SyncReport]:
    """Read both sources, normalize every record and reconcile them."""
    crm = normalize_all(crm_adapter(settings).fetch(), settings)
    cal = normalize_all(calendar_adapter(settings).fetch(), settings)
    return reconcile(crm, cal, settings, now)
