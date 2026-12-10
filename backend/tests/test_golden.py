"""The full pipeline on the provided data against the expected reconciliation (DATA_FINDINGS §3, spec B.7).

This is *our* reconciliation, one defensible answer: the table below is written by hand from the data audit, not
generated from the code's output.
"""

from __future__ import annotations

import datetime as dt

import pytest

from app.models import UnifiedMeeting
from app.reconcile import run_pipeline

NOW = dt.datetime(2025, 4, 1, 12, 0, tzinfo=dt.UTC)

#: (CRM id, Calendar id, match status, conflicts as (field, severity, newer_source), sorted issue codes, superseded)
GOLDEN: list[tuple[str | None, str | None, str, list[tuple[str, str, str | None]], list[str], list[str]]] = [
    ("CRM-1001", "CAL-A1", "matched", [], [], []),
    (None, "CAL-A3", "calendar_only", [], [], []),
    ("CRM-1002", "CAL-A2", "matched", [("mode", "high", "crm")], [], []),
    ("CRM-1004", "CAL-A4", "matched", [("start", "high", "crm")], ["TIMEZONE_EXPLICIT"], []),
    ("CRM-1003", None, "crm_only", [], [], []),
    ("CRM-1006", "CAL-A7", "matched", [], [], []),
    (None, "CAL-A11", "calendar_only", [],
     ["FORMAT_INCONSISTENT", "MISSING_FIELD", "MISSING_FIELD", "MISSING_FIELD"], []),
    ("CRM-1008", "CAL-A9", "matched", [], ["DATE_REPAIRED"], []),
    ("CRM-1005", "CAL-A6", "matched", [("start", "high", "calendar")], ["POSSIBLE_DUPLICATE"], ["CAL-A5"]),
    (None, "CAL-A18", "calendar_only", [], [], []),
    ("CRM-1007", "CAL-A8", "matched", [], ["MISSING_FIELD"], []),
    ("CRM-1009", "CAL-A10", "matched", [("status", "high", "crm")], [], []),
    ("CRM-1010", None, "crm_only", [], ["MISSING_FIELD"], []),
    ("CRM-1011", "CAL-A12", "matched", [], [], []),
    ("CRM-1012", "CAL-A13", "matched", [], [], []),
    ("CRM-1013", "CAL-A14", "matched", [], [], []),
    ("CRM-1014", "CAL-A15", "matched", [], ["MISSING_FIELD"], []),
    ("CRM-1018", "CAL-A21", "matched", [], [], []),
    ("CRM-1015", "CAL-A16", "matched", [], ["EMAIL_REPAIRED"], []),
    ("CRM-1016", "CAL-A17", "matched", [("start", "high", "calendar")], [], []),
    (None, "CAL-A19", "calendar_only", [], [], []),
    ("CRM-1017", "CAL-A20", "matched", [("location", "low", "crm")], ["EMAIL_INVALID", "PLACEHOLDER_VALUE"], []),
    ("CRM-1019", "CAL-A22", "matched", [], [], []),
    ("CRM-1020", None, "crm_only", [], [], []),
]

EXPECTED_COUNTS = {
    "crm_records": 20, "calendar_records": 22, "meetings": 24, "matched": 17, "crm_only": 3, "calendar_only": 4,
    "superseded": 1, "conflicts_high": 5, "conflicts_low": 1, "issues": 13,
}
EXPECTED_ISSUE_COUNTS = {
    "DATE_REPAIRED": 1, "EMAIL_INVALID": 1, "EMAIL_REPAIRED": 1, "FORMAT_INCONSISTENT": 1, "MISSING_FIELD": 6,
    "PLACEHOLDER_VALUE": 1, "POSSIBLE_DUPLICATE": 1, "TIMEZONE_EXPLICIT": 1,
}


@pytest.fixture(scope="module")
def output(settings):
    return run_pipeline(settings, now=NOW)


@pytest.fixture(scope="module")
def meetings(output) -> list[UnifiedMeeting]:
    return output[0]


@pytest.fixture(scope="module")
def by_member(meetings) -> dict[str, UnifiedMeeting]:
    return {ref.id: m for m in meetings for ref in m.sources}


def _row(m: UnifiedMeeting):
    ids = {ref.system: ref.id for ref in m.sources}
    return (
        ids.get("crm"),
        ids.get("calendar"),
        m.match_status,
        [(c.field, c.severity, c.newer_source) for c in m.conflicts],
        sorted(i.code.value for i in m.issues),
        [d.id for d in m.duplicates],
    )


def test_meetings_in_order_match_golden_table(meetings):
    assert len(meetings) == len(GOLDEN)
    for position, (meeting, expected) in enumerate(zip(meetings, GOLDEN, strict=True), 1):
        assert _row(meeting) == expected, f"row {position}"


def test_report_counts(output):
    _, report = output
    assert report.counts.model_dump() == EXPECTED_COUNTS
    assert report.issue_counts == EXPECTED_ISSUE_COUNTS
    assert report.unmatched_crm == ["CRM-1003", "CRM-1010", "CRM-1020"]
    assert report.unmatched_calendar == ["CAL-A11", "CAL-A18", "CAL-A19", "CAL-A3"]
    (group,) = report.duplicate_groups
    assert (group.primary_id, group.superseded_ids) == ("CAL-A6", ["CAL-A5"])
    assert report.generated_at == NOW
    assert report.settings["business_tz"] == "America/New_York"
    assert len(report.assumptions) == 5


def test_issues_and_conflicts_stay_separate(meetings):
    for m in meetings:
        member_ids = {ref.id for ref in m.sources} | {d.id for d in m.duplicates}
        assert {i.source_id for i in m.issues} <= member_ids


def test_single_source_meetings_have_no_match_data(meetings):
    for m in meetings:
        if m.match_status != "matched":
            assert (m.confidence, m.match_reasons, m.score_breakdown, m.conflicts) == (None, [], None, [])
        else:
            assert m.confidence is not None and len(m.match_reasons) == 5


# --- field spot checks -----------------------------------------------------------------------------------------------

def test_1001_completed_and_more_specific_location(by_member):
    f = by_member["CRM-1001"].fields
    assert f.location.status == "compatible"
    assert f.status.status == "compatible"
    assert f.status.values.model_dump() == {"crm": "Completed", "calendar": "confirmed"}


def test_1002_mode_conflict_covers_location(by_member):
    m = by_member["CRM-1002"]
    assert (m.fields.mode.value, m.fields.mode.source, m.fields.mode.status) == ("virtual", "calendar", "conflict")
    assert m.fields.location.status == "conflict"
    assert m.fields.location.value == "Zoom - https://zoom.us/j/98765432100"
    (conflict,) = m.conflicts
    assert conflict.related_fields == ["location"]


def test_1004_start_from_calendar_in_edt(by_member):
    start = by_member["CRM-1004"].fields.start
    assert (start.value, start.source) == ("2025-03-13T15:00:00-04:00", "calendar")
    assert start.values.crm == "2025-03-13T14:00:00-04:00"
    assert "60 min" in by_member["CRM-1004"].conflicts[0].message


def test_1007_time_from_calendar(by_member):
    m = by_member["CRM-1007"]
    assert m.fields.start.status == "missing"
    assert m.fields.start.value == "2025-03-18T15:00:00-04:00"
    assert m.fields.mode.status == "agree"
    assert (m.fields.status.status, m.fields.status.values.crm) == ("compatible", "Scheduled")


def test_1009_cancellation_wins(by_member):
    m = by_member["CRM-1009"]
    assert (m.fields.status.value, m.fields.status.source, m.fields.status.status) == ("cancelled", "crm", "conflict")
    assert m.status == "cancelled"
    assert m.fields.notes.value == m.sources[0].raw["notes"]


def test_1011_and_1012(by_member):
    assert by_member["CRM-1011"].fields.location.status == "compatible"
    assert by_member["CRM-1011"].fields.title.status == "compatible"
    assert by_member["CRM-1012"].fields.location.status == "compatible"
    assert by_member["CRM-1012"].fields.mode.status == "agree"


def test_1013_owner_and_organizer_are_roles(by_member):
    owner = by_member["CRM-1013"].fields.owner
    assert owner.status == "compatible"
    assert owner.values.model_dump() == {"crm": "Sarah Chen", "calendar": "priya.sharma@firma.com"}


def test_1017_placeholder_client(by_member):
    f = by_member["CRM-1017"].fields
    assert f.client_name.status == "missing"
    assert "placeholder" in f.client_name.reason
    assert (f.client_company.status, f.client_company.value) == ("single_source", "Fund VII Investors")
    assert f.location.value == "The Palm Restaurant"


def test_user_visible_wording(by_member):
    m1002 = by_member["CRM-1002"]
    assert "in person" in m1002.conflicts[0].message and "in_person" not in m1002.conflicts[0].message
    assert m1002.fields.meeting_link.reason.startswith("not applicable")
    assert by_member["CRM-1007"].fields.location.reason.startswith("not applicable")
    assert "same location" in by_member["CRM-1016"].match_reasons
    assert by_member["CRM-1003"].fields.title.reason == "only in the CRM (CRM-only meeting)"
    assert by_member["CRM-1010"].fields.title.reason == "only in the CRM (CRM-only meeting)"
    assert by_member["CAL-A3"].fields.client_name.reason == "not recorded (calendar-only meeting)"
    assert by_member["CAL-A3"].fields.attendees.reason == "only the calendar records attendees"
    a11 = by_member["CAL-A11"].fields
    for empty in (a11.location, a11.attendees, a11.notes):
        assert empty.reason == "the calendar record has no value", empty
    assert a11.client_name.reason == "not recorded (calendar-only meeting)"
    for m in by_member.values():
        for _, value in m.fields:
            assert "None" not in value.reason
            if value.value not in (None, [], ""):
                assert not value.reason.startswith("not recorded"), (m.id, value)


def test_superseded_duplicate_attached(by_member):
    m = by_member["CAL-A6"]
    (duplicate,) = m.duplicates
    assert (duplicate.id, duplicate.primary_id, duplicate.system) == ("CAL-A5", "CAL-A6", "calendar")
    assert "possible duplicate of CAL-A6" in duplicate.reason
    assert "CAL-A5" not in by_member


def test_top_level_values_mirror_fields(meetings):
    for m in meetings:
        assert m.title == m.fields.title.value
        assert (m.start.isoformat() if m.start else None) == (
            m.fields.start.value if m.start else None
        )
        assert m.status == (m.fields.status.value or "unknown")
        for _, value in m.fields:
            assert value.reason
