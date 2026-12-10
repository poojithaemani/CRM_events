"""Merge the CRM and Calendar records of one meeting into per-field values, and find where they disagree.

Every field gets a ``FieldValue``: the value shown, which source it came from, both sources' own values, a status and
a one-sentence reason. The shown value follows a fixed, general precedence (PLAN §3.4): the CRM owns the business
relationship (client, company, owner, title, notes), the Calendar owns logistics (times, place, link, attendees).

Grading answers "could this difference mislead someone?", which is stricter than the matcher's "is this probably
the same meeting?". That is why location grading here does not reuse the matcher's lenient overlap tier: "Boston
Office" and "NYC Office" share a word but would send someone to the wrong city.

Merging raises no data-quality issues (normalization already did). It only produces ``Conflict`` entries, one per
disagreement: a mode conflict (in person vs virtual) also explains the location difference, so that is reported once.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable
from typing import Any, Literal

from app.config import Settings
from app.models import (
    Conflict,
    FieldScalar,
    FieldStatus,
    FieldValue,
    IssueCode,
    MeetingFields,
    NormalizedEvent,
    Source,
    SourceValues,
)
from app.normalize.common import infer_mode_from_location, without_urls
from app.reconcile.common import human_mode, location_words, minutes_between, place_identifiers

#: Generic place words ignored when deciding whether two differently worded locations still name the same place.
GRADING_STOPWORDS: frozenset[str] = frozenset(
    {"office", "room", "floor", "conference", "hq", "suite", "building", "main"}
)

_LABEL: dict[Source, str] = {"crm": "CRM", "calendar": "calendar"}
_OTHER: dict[Source, Source] = {"crm": "calendar", "calendar": "crm"}

Grade = tuple[FieldStatus, str]


def _present(value: FieldScalar) -> bool:
    return value is not None and value != [] and value != ""


def _iso(value: dt.datetime | None) -> str | None:
    return value.isoformat() if value else None


def _when(event: NormalizedEvent | None) -> str | None:
    """Start as ISO-8601, or just the date when the time of day is unknown."""
    if event is None:
        return None
    if event.start:
        return event.start.isoformat()
    return event.date.isoformat() if event.date else None


def _same_text(a: str, b: str) -> bool:
    return " ".join(a.casefold().split()) == " ".join(b.casefold().split())


class _Merger:
    """Builds the fields of one meeting, collecting conflicts as it goes."""

    def __init__(self, crm: NormalizedEvent | None, cal: NormalizedEvent | None, settings: Settings) -> None:
        self.crm = crm
        self.cal = cal
        self.settings = settings
        self.conflicts: list[Conflict] = []
        self.mode_conflict: Conflict | None = None
        self.link_conflict: Conflict | None = None
        present = [e for e in (crm, cal) if e is not None]
        #: For a one-source meeting, e.g. "CRM-only meeting".
        self.single_kind = f"{_LABEL[present[0].source]}-only meeting" if len(present) == 1 else None
        self.newer = _newer_source(crm, cal)

    # -- generic -------------------------------------------------------------------------------------------------------

    def field(
        self,
        crm_value: FieldScalar,
        cal_value: FieldScalar,
        *,
        prefer: Source,
        recorded_by: tuple[Source, ...] = ("crm", "calendar"),
        grade: Callable[[FieldScalar, FieldScalar], Grade] | None = None,
        absent_reason: str | None = None,
        noun: str = "this",
        not_applicable: Callable[[NormalizedEvent], str | None] | None = None,
    ) -> FieldValue:
        """Choose the shown value by precedence and assign a status.

        ``recorded_by`` lists the systems that have this field at all; a field only one system records, or any field
        of a single-source meeting, is ``single_source`` when present. ``noun`` names the field in reasons.
        ``not_applicable`` explains why a side's value is absent by design (e.g. a virtual meeting has no room); the
        status stays ``missing``, but the reason says it is expected.
        """
        values: dict[Source, FieldScalar] = {"crm": crm_value, "calendar": cal_value}
        present = [s for s in (prefer, _OTHER[prefer]) if _present(values[s])]
        shown: Source | None = present[0] if present else None
        value = values[shown] if shown else None

        status: FieldStatus
        if not present:
            status, reason = "missing", absent_reason or self._absent_reason(recorded_by)
        elif len(recorded_by) == 1:
            status, reason = "single_source", f"only the {_LABEL[recorded_by[0]]} records {noun}"
        elif self.single_kind:
            status, reason = "single_source", self._only_in(present[0])
        elif len(present) == 1:
            absent = self.crm if present[0] == "calendar" else self.cal
            by_design = not_applicable(absent) if not_applicable and absent else None
            status, reason = "missing", by_design or f"only the {_LABEL[present[0]]} has a value"
        else:
            assert grade is not None, "fields recorded by both systems need a grading rule"
            status, reason = grade(crm_value, cal_value)
        return FieldValue(value=value, source=shown, values=SourceValues(**values), status=status, reason=reason)

    def _only_in(self, source: Source) -> str:
        """Reason for a value in a one-source meeting, e.g. "only in the CRM (CRM-only meeting)"."""
        return f"only in the {_LABEL[source]} ({self.single_kind})"

    def _absent_reason(self, recorded_by: tuple[Source, ...]) -> str:
        """Why a field has no value, naming the record that could have had one.

        In a single-source meeting a field only the other system records reads "not recorded (CRM-only meeting)",
        so it does not look as if a record had been checked.
        """
        sides = [s for s in recorded_by if (self.crm if s == "crm" else self.cal) is not None]
        if not sides:
            return f"not recorded ({self.single_kind})"
        if len(sides) == 1:
            return _no_value(sides[0])
        return "neither source has a value"

    def conflict(self, field: str, severity: Literal["high", "low"], crm: str | None, calendar: str | None,
                 shown: str | None, message: str) -> Conflict:
        conflict = Conflict(field=field, severity=severity, crm=crm, calendar=calendar, shown=shown,
                            newer_source=self.newer, message=message)
        self.conflicts.append(conflict)
        return conflict

    # -- graders -------------------------------------------------------------------------------------------------------

    @staticmethod
    def free_text(what: str) -> Callable[[FieldScalar, FieldScalar], Grade]:
        def grade(a: FieldScalar, b: FieldScalar) -> Grade:
            if _same_text(str(a), str(b)):
                return "agree", f"same {what}"
            return "compatible", "free-text wording differs; both shown"
        return grade

    def grade_owner(self, _a: FieldScalar, _b: FieldScalar) -> Grade:
        assert self.crm is not None and self.cal is not None
        owner = self.crm.owner_key
        if owner and owner == self.cal.owner_key:
            return "agree", "the relationship owner organized the meeting"
        roles = "relationship owner and organizer are different roles"
        if owner is None:  # a name that yields no person key cannot be looked up among the attendees
            who = f"'{self.crm.owner}' could not be matched to an attendee" if self.crm.owner else \
                "the CRM owner could not be identified"
            return "compatible", f"{roles}; {who}"
        attends = "attends" if owner in self.cal.people else "does not attend"
        return "compatible", f"{roles}; {owner} {attends}"

    def grade_mode(self, a: FieldScalar, b: FieldScalar) -> Grade:
        if a == b:
            return "agree", f"both {human_mode(str(a))}"
        assert self.crm is not None and self.cal is not None
        crm_text = _with_place(human_mode(str(a)), self.crm.location)
        cal_text = _with_place(human_mode(str(b)), self.cal.location)
        self.mode_conflict = self.conflict(
            "mode", "high", crm_text, cal_text, human_mode(str(b)),
            f"CRM says {crm_text}, calendar says {cal_text}; showing the calendar",
        )
        return "conflict", f"{human_mode(str(a))} vs {human_mode(str(b))}"

    def grade_location(self, a: FieldScalar, b: FieldScalar) -> Grade:
        assert self.crm is not None and self.cal is not None
        ta, tb = location_words(str(a)), location_words(str(b))
        sa, sb = " ".join(ta), " ".join(tb)
        if sa == sb:
            return "agree", "same location"
        shorter, longer = sorted((sa, sb), key=len)
        if f" {shorter} " in f" {longer} ":
            return "compatible", "one is more specific"

        crm_mode, cal_mode = self.crm.mode, self.cal.mode
        if "unknown" not in (crm_mode, cal_mode) and crm_mode != cal_mode:
            if self.mode_conflict is not None:
                self.mode_conflict.related_fields.append("location")
            return "conflict", f"follows from the {human_mode(crm_mode)} vs {human_mode(cal_mode)} conflict"

        severity: Literal["high", "low"]
        # From here on URLs carry no evidence about the place: their digits are meeting ids, not rooms or floors.
        ids_a, ids_b = place_identifiers(str(a)), place_identifiers(str(b))
        words_a, words_b = set(location_words(without_urls(str(a)))), set(location_words(without_urls(str(b))))
        # Both records virtual is not enough: "NYC Office" on a meeting the CRM types as virtual is still a place,
        # so the platform rule applies only when both location strings themselves read as virtual.
        if infer_mode_from_location(str(a)) == infer_mode_from_location(str(b)) == "virtual":
            if self.link_conflict is not None:  # the link difference already says it; count it once
                self.link_conflict.related_fields.append("location")
                return "conflict", "follows from the meeting link difference"
            severity, why = "low", "different virtual platform or link"
        elif ids_a and ids_b and ids_a != ids_b:
            severity, why = "high", "different room/floor"
        elif (words_a - GRADING_STOPWORDS) & (words_b - GRADING_STOPWORDS):
            severity, why = "low", "wording differs but overlaps"
        else:
            severity, why = "high", "different places"
        self.conflict("location", severity, str(a), str(b), str(b),
                      f"location differs ({why}): CRM '{a}', calendar '{b}'")
        return "conflict", why

    def grade_link(self, a: FieldScalar, b: FieldScalar) -> Grade:
        if a == b:
            return "agree", "same link"
        self.link_conflict = self.conflict("meeting_link", "low", str(a), str(b), str(b),
                                           "meeting links differ; showing the calendar's")
        return "conflict", "the links differ"

    # -- special fields --------------------------------------------------------------------------------------------

    def start(self) -> FieldValue:
        crm, cal = self.crm, self.cal
        crm_when, cal_when = _when(crm), _when(cal)
        values = SourceValues(crm=crm_when, calendar=cal_when)
        # Precedence: calendar time, CRM time, then a bare date from either.
        options: list[tuple[Source, NormalizedEvent | None]] = [("calendar", cal), ("crm", crm)]
        timed = [(s, e) for s, e in options if e is not None and e.start is not None]
        dated = [(s, e) for s, e in options if e is not None and e.date is not None]
        shown_source = (timed or dated or [(None, None)])[0][0]
        value = _when(crm if shown_source == "crm" else cal) if shown_source else None

        def result(status: FieldStatus, reason: str) -> FieldValue:
            return FieldValue(value=value, source=shown_source, values=values, status=status, reason=reason)

        if crm is None or cal is None:
            single = crm or cal
            assert single is not None
            if value is None:
                return result("missing", _no_value(single.source))
            return result("single_source", self._only_in(single.source))

        if crm.start is not None and cal.start is not None:
            gap = abs(minutes_between(crm.start, cal.start))
            tolerance = self.settings.time_conflict_tolerance_min
            if gap == 0:
                return result("agree", "same start time")
            if gap < tolerance:
                return result("compatible", f"starts {gap:.0f} min apart, within the {tolerance}-min tolerance")
            self.conflict("start", "high", crm_when, cal_when, value,
                          f"start differs by {gap:.0f} min: {_describe_starts(crm.start, cal.start)}")
            return result("conflict", f"starts {gap:.0f} min apart (tolerance {tolerance} min)")

        # At least one time of day is unknown, so only the dates can be compared.
        if crm.date is not None and cal.date is not None:
            if crm.date != cal.date:
                self.conflict("start", "high", crm_when, cal_when, value,
                              f"dates differ: CRM {crm.date.isoformat()}, calendar {cal.date.isoformat()}")
                return result("conflict", "the dates differ")
            unknown = [_LABEL[e.source] for e in (crm, cal) if e.start is None]
            return result("missing", f"{' and '.join(unknown)} time unknown; the dates agree")
        if shown_source is None:
            return result("missing", "neither source has a date")
        return result("missing", f"only the {_LABEL[shown_source]} has a date")

    def status(self) -> FieldValue:
        crm, cal = self.crm, self.cal
        values = SourceValues(crm=crm.status_raw if crm else None, calendar=cal.status_raw if cal else None)

        def result(source: Source | None, status: FieldStatus, reason: str) -> FieldValue:
            event = crm if source == "crm" else cal if source == "calendar" else None
            value = event.status if event else None
            return FieldValue(value=value, source=source, values=values, status=status, reason=reason)

        if crm is None or cal is None:
            single = crm or cal
            assert single is not None
            if single.status_raw is None:
                return result(None, "missing", _no_value(single.source))
            if single.status == "unknown":
                return result(None, "missing", f"the {_LABEL[single.source]} status is not recognized")
            return result(single.source, "single_source", self._only_in(single.source))

        known = [e for e in (crm, cal) if e.status != "unknown"]
        if not known:
            return result(None, "missing", "neither source has a recognized status")
        if len(known) == 1:
            other = _OTHER[known[0].source]
            return result(known[0].source, "missing", f"the {_LABEL[other]} status is missing or unrecognized")

        cancelled = [e for e in (crm, cal) if e.status == "cancelled"]
        if len(cancelled) == 1:
            side = cancelled[0]
            active = cal if side is crm else crm
            reason = (f"cancelled in {_LABEL[side.source]}; still active in {_LABEL[active.source]} "
                      f"({active.status_raw})")
            self.conflict("status", "high", crm.status_raw, cal.status_raw, "cancelled",
                          f"{reason}; showing cancelled so nobody attends a cancelled meeting")
            return result(side.source, "conflict", reason)

        if crm.status == cal.status:
            if (crm.status_raw or "").casefold() == (cal.status_raw or "").casefold():
                return result("crm", "agree", f"both {crm.status}")
            completed = next((e for e in (crm, cal) if e.status_detail == "completed"), None)
            if completed is not None:
                reason = f"{completed.status_raw} is a {completed.status} meeting that has taken place"
            else:
                reason = f"'{crm.status_raw}' and '{cal.status_raw}' both mean {crm.status}"
            return result("crm", "compatible", reason)

        reason = f"CRM says {crm.status_raw}, calendar says {cal.status_raw}"
        self.conflict("status", "low", crm.status_raw, cal.status_raw, crm.status, f"{reason}; showing the CRM")
        return result("crm", "conflict", reason)


def _no_value(source: Source) -> str:
    return f"the {_LABEL[source]} record has no value"


def _with_place(mode: str, location: str | None) -> str:
    return f"{mode} ({location})" if location else mode


def _describe_starts(crm: dt.datetime, cal: dt.datetime) -> str:
    fmt = "%H:%M" if crm.date() == cal.date() else "%Y-%m-%d %H:%M"
    crm_zone, cal_zone = crm.tzname(), cal.tzname()
    if crm_zone == cal_zone:
        return f"CRM {crm.strftime(fmt)}, calendar {cal.strftime(fmt)} ({cal_zone})"
    return f"CRM {crm.strftime(fmt)} {crm_zone}, calendar {cal.strftime(fmt)} {cal_zone}"


def _newer_source(crm: NormalizedEvent | None, cal: NormalizedEvent | None) -> Source | None:
    if not (crm and cal and crm.created_at and cal.created_at) or crm.created_at == cal.created_at:
        return None
    return "crm" if crm.created_at > cal.created_at else "calendar"


def merge_fields(
    crm: NormalizedEvent | None, cal: NormalizedEvent | None, settings: Settings
) -> tuple[MeetingFields, list[Conflict]]:
    """Merge one meeting's records (either may be ``None`` for a single-source meeting).

    Returns the fields and the conflicts, sorted high severity first, then by field name.
    """
    if crm is None and cal is None:
        raise ValueError("a meeting needs at least one record")
    m = _Merger(crm, cal, settings)
    internal = crm is not None and crm.is_internal is True
    placeholders = {i.field for i in crm.issues if i.code == IssueCode.PLACEHOLDER_VALUE} if crm else set()

    def crm_absent(field: str) -> str | None:
        if internal:
            return "no client (internal meeting)"
        return "the CRM value is a placeholder, not a real value" if field in placeholders else None

    def crm_(attr: str) -> FieldScalar:
        return getattr(crm, attr) if crm is not None else None

    def cal_(attr: str) -> FieldScalar:
        return getattr(cal, attr) if cal is not None else None

    def mode(e: NormalizedEvent | None) -> str | None:
        return e.mode if e is not None and e.mode != "unknown" else None

    def no_place(e: NormalizedEvent) -> str | None:
        return f"not applicable: {_LABEL[e.source]} records a virtual meeting (no location)" \
            if e.mode == "virtual" else None

    def no_link(e: NormalizedEvent) -> str | None:
        return f"not applicable: {_LABEL[e.source]} records an in-person meeting (no link)" \
            if e.mode == "in_person" else None

    calendar_only: dict[str, Any] = {"prefer": "calendar", "recorded_by": ("calendar",)}
    crm_only: dict[str, Any] = {"prefer": "crm", "recorded_by": ("crm",)}
    # Order matters: mode and link are graded before location, because a mode or link conflict already explains a
    # location difference, and each disagreement is reported once.
    mode_value = m.field(mode(crm), mode(cal), prefer="calendar", grade=m.grade_mode)
    link_value = m.field(crm_("meeting_link"), cal_("meeting_link"), prefer="calendar", grade=m.grade_link,
                         not_applicable=no_link)
    location_value = m.field(crm_("location"), cal_("location"), prefer="calendar", grade=m.grade_location,
                             not_applicable=no_place)
    fields = MeetingFields(
        title=m.field(crm_("title"), cal_("title"), prefer="crm", grade=m.free_text("title")),
        start=m.start(),
        end=m.field(None, _iso(cal.end) if cal else None, noun="the end time", **calendar_only),
        client_name=m.field(crm_("client_name"), None, absent_reason=crm_absent("client_name"), noun="the client",
                            **crm_only),
        client_company=m.field(crm_("company"), None, absent_reason=crm_absent("client_company"),
                               noun="the client's company", **crm_only),
        owner=m.field(crm_("owner"), cal_("owner"), prefer="crm", grade=m.grade_owner),
        mode=mode_value,
        location=location_value,
        meeting_link=link_value,
        attendees=m.field(None, cal_("attendees"), noun="attendees", **calendar_only),
        status=m.status(),
        notes=m.field(crm_("notes"), cal_("notes"), prefer="crm", grade=m.free_text("notes")),
        is_recurring=m.field(None, cal_("is_recurring"), noun="recurrence", **calendar_only),
    )
    conflicts = sorted(m.conflicts, key=lambda c: (c.severity != "high", c.field))
    return fields, conflicts
