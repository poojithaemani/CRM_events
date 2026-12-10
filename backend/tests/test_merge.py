"""Field merging and conflict grading on synthetic records."""

from __future__ import annotations

import pytest

from app.config import Settings
from app.reconcile.merge import merge_fields
from app.reconcile.pipeline import meeting_id
from tests.helpers import make_event

SETTINGS = Settings.from_env({})


def pair(crm: dict | None = None, cal: dict | None = None, settings: Settings = SETTINGS):
    """Merge a synthetic CRM/Calendar pair; both default to the same 10:00 meeting."""
    return merge_fields(make_event("crm", **(crm or {})), make_event("calendar", **(cal or {})), settings)


def conflict_tuples(conflicts):
    return [(c.field, c.severity) for c in conflicts]


# --- start -----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("cal_start", "status", "conflicts"),
    [
        ("2025-06-02T10:00", "agree", []),
        ("2025-06-02T10:14", "compatible", []),
        ("2025-06-02T10:15", "conflict", [("start", "high")]),
        ("2025-06-02T10:16", "conflict", [("start", "high")]),
    ],
)
def test_start_tolerance_boundary(cal_start, status, conflicts):
    fields, found = pair(cal={"start": cal_start})
    assert fields.start.status == status
    assert conflict_tuples(found) == conflicts
    assert fields.start.source == "calendar"


def test_start_tolerance_is_configurable():
    settings = Settings.from_env({"TIME_CONFLICT_TOLERANCE_MIN": "30"})
    assert pair(cal={"start": "2025-06-02T10:29"}, settings=settings)[0].start.status == "compatible"
    assert pair(cal={"start": "2025-06-02T10:30"}, settings=settings)[0].start.status == "conflict"


def test_start_difference_uses_real_minutes_across_dst():
    fields, conflicts = pair(crm={"start": "2025-03-09T01:30"}, cal={"start": "2025-03-09T03:30"})
    assert fields.start.status == "conflict"
    assert "60 min" in conflicts[0].message


def test_unknown_crm_time_on_another_date_is_a_conflict():
    fields, conflicts = pair(crm={"start": None, "date": make_event(start="2025-06-03T00:00").date})
    assert fields.start.status == "conflict"
    assert conflict_tuples(conflicts) == [("start", "high")]
    assert "dates differ" in conflicts[0].message
    assert fields.start.values.crm == "2025-06-03"


def test_unknown_crm_time_on_the_same_date_is_missing():
    fields, conflicts = pair(crm={"start": None, "date": make_event().date})
    assert fields.start.status == "missing" and conflicts == []
    assert fields.start.value == "2025-06-02T10:00:00-04:00"
    assert fields.start.reason == "CRM time unknown; the dates agree"


# --- status ----------------------------------------------------------------------------------------------------------

def _status(raw: str, canonical: str, detail: str | None = None) -> dict:
    return {"status_raw": raw, "status": canonical, "status_detail": detail}


def test_completed_and_confirmed_are_compatible():
    fields, conflicts = pair(crm=_status("Completed", "confirmed", "completed"), cal=_status("confirmed", "confirmed"))
    assert fields.status.status == "compatible" and conflicts == []
    assert fields.status.values.model_dump() == {"crm": "Completed", "calendar": "confirmed"}
    assert fields.status.value == "confirmed"


@pytest.mark.parametrize("cancelled_side", ["crm", "cal"])
def test_cancellation_in_either_source_wins(cancelled_side):
    cancelled, active = _status("Cancelled", "cancelled"), _status("confirmed", "confirmed")
    crm, cal = (cancelled, active) if cancelled_side == "crm" else (active, cancelled)
    fields, conflicts = pair(crm=crm, cal=cal)
    assert fields.status.value == "cancelled"
    assert fields.status.source == ("crm" if cancelled_side == "crm" else "calendar")
    assert conflict_tuples(conflicts) == [("status", "high")]


def test_both_cancelled_agree():
    fields, conflicts = pair(crm=_status("cancelled", "cancelled"), cal=_status("Cancelled", "cancelled"))
    assert fields.status.status == "agree" and conflicts == []


def test_other_status_disagreement_shows_crm_with_low_conflict():
    fields, conflicts = pair(crm=_status("Tentative", "tentative"), cal=_status("confirmed", "confirmed"))
    assert (fields.status.value, fields.status.source) == ("tentative", "crm")
    assert conflict_tuples(conflicts) == [("status", "low")]


def test_unknown_status_is_missing():
    fields, conflicts = pair(crm=_status("postponed", "unknown"), cal=_status("confirmed", "confirmed"))
    assert (fields.status.status, fields.status.value, fields.status.source) == ("missing", "confirmed", "calendar")
    assert conflicts == []


# --- location and mode -----------------------------------------------------------------------------------------------

def _where(location: str | None, mode: str) -> dict:
    return {"location": location, "mode": mode}


@pytest.mark.parametrize(
    ("crm_loc", "cal_loc", "mode", "status", "conflicts"),
    [
        ("HQ - Conference Room B", "Conference Room B", "in_person", "compatible", []),
        ("Room 4A", "Room 4A", "in_person", "agree", []),
        ("Conference Room A", "HQ - Conference Room B", "in_person", "conflict", [("location", "high")]),
        ("Boston Office", "NYC Office - 12th Floor", "in_person", "conflict", [("location", "high")]),
        ("The Palm - DC", "The Palm Restaurant", "in_person", "conflict", [("location", "low")]),
        ("Zoom", "Microsoft Teams", "virtual", "conflict", [("location", "low")]),
        (None, "Room 4A", "in_person", "missing", []),
    ],
)
def test_location_grading(crm_loc, cal_loc, mode, status, conflicts):
    fields, found = pair(crm=_where(crm_loc, mode), cal=_where(cal_loc, mode))
    assert fields.location.status == status
    assert conflict_tuples(found) == conflicts


def test_mode_conflict_explains_location_once():
    fields, conflicts = pair(crm=_where("NYC Office", "in_person"), cal=_where("Zoom - https://zoom.us/j/1", "virtual"))
    assert conflict_tuples(conflicts) == [("mode", "high")]
    assert conflicts[0].related_fields == ["location"]
    assert conflicts[0].crm == "in person (NYC Office)"  # display strings use plain words
    assert fields.location.status == "conflict"
    assert "follows from" in fields.location.reason
    assert (fields.mode.value, fields.mode.source) == ("virtual", "calendar")


def test_unknown_mode_is_missing_not_conflict():
    fields, conflicts = pair(crm=_where(None, "virtual"), cal=_where(None, "unknown"))
    assert fields.mode.status == "missing" and conflicts == []


def test_different_links_are_a_low_conflict():
    fields, conflicts = pair(crm={"meeting_link": "https://a.example/1"}, cal={"meeting_link": "https://b.example/2"})
    assert fields.meeting_link.status == "conflict"
    assert conflict_tuples(conflicts) == [("meeting_link", "low")]


# --- free text and roles ---------------------------------------------------------------------------------------------

def test_title_and_notes_never_conflict():
    fields, conflicts = pair(crm={"title": "Budget review", "notes": "x"}, cal={"title": "Hiring", "notes": "y"})
    assert (fields.title.status, fields.notes.status) == ("compatible", "compatible")
    assert (fields.title.source, fields.title.value) == ("crm", "Budget review")
    assert conflicts == []
    assert pair(crm={"title": "Budget  Review"}, cal={"title": "budget review"})[0].title.status == "agree"


def test_owner_never_conflicts():
    crm = {"owner": "Ann Lee", "owner_key": "ann.lee"}
    attending = {"owner": "bo@corp.example", "owner_key": "bo", "people": ["ann.lee", "bo"]}
    fields, conflicts = pair(crm=crm, cal=attending)
    assert fields.owner.status == "compatible" and conflicts == []
    assert fields.owner.reason.endswith("ann.lee attends")
    absent = {**attending, "people": ["bo"]}
    assert pair(crm=crm, cal=absent)[0].owner.reason.endswith("ann.lee does not attend")
    assert pair(crm=crm, cal={"owner": "ann.lee@corp.example", "owner_key": "ann.lee"})[0].owner.status == "agree"


# --- source-specific fields and single-source meetings ---------------------------------------------------------------

def test_fields_only_one_system_records():
    fields, _ = pair(crm={"client_name": "Ann Lee", "company": None}, cal={"attendees": ["a@x.io"],
                                                                       "is_recurring": True})
    assert (fields.client_name.status, fields.client_name.source) == ("single_source", "crm")
    assert fields.client_company.status == "missing"
    assert (fields.attendees.status, fields.attendees.value) == ("single_source", ["a@x.io"])
    assert (fields.is_recurring.status, fields.is_recurring.value) == ("single_source", True)
    assert fields.end.status == "single_source"


def test_internal_meeting_has_no_client_by_design():
    fields, _ = pair(crm={"is_internal": True})
    assert fields.client_name.reason == "no client (internal meeting)"


def test_single_source_meeting():
    fields, conflicts = merge_fields(make_event("crm", title="Budget review", location="Room 1"), None, SETTINGS)
    assert conflicts == []
    assert fields.title.status == "single_source"
    assert fields.title.values.model_dump() == {"crm": "Budget review", "calendar": None}
    assert fields.start.status == "single_source"
    assert fields.attendees.status == "missing"
    for _, value in fields:
        assert value.reason
        assert set(value.values.model_dump()) == {"crm", "calendar"}


def test_merge_needs_a_record():
    with pytest.raises(ValueError):
        merge_fields(None, None, SETTINGS)


# --- conflict metadata -----------------------------------------------------------------------------------------------

def test_newer_source_hint():
    _, conflicts = pair(crm={"created_at": "2025-05-02T00:00:00+00:00"}, cal={"start": "2025-06-02T11:00"})
    assert conflicts[0].newer_source == "crm"
    _, conflicts = pair(crm={"created_at": None}, cal={"start": "2025-06-02T11:00"})
    assert conflicts[0].newer_source is None
    _, conflicts = pair(cal={"start": "2025-06-02T11:00"})  # equal creation times
    assert conflicts[0].newer_source is None


def test_conflicts_sorted_high_first():
    _, conflicts = pair(crm={**_status("Tentative", "tentative")}, cal={"start": "2025-06-02T12:00"})
    assert conflict_tuples(conflicts) == [("start", "high"), ("status", "low")]


def test_meeting_id_ignores_member_order():
    assert meeting_id(["crm:A", "calendar:B"]) == meeting_id(["calendar:B", "crm:A"])
    assert meeting_id(["crm:A"]) != meeting_id(["calendar:A"])
    assert meeting_id(["crm:A"]).startswith("mtg_") and len(meeting_id(["crm:A"])) == 14


# --- wording (user-visible text) -------------------------------------------------------------------------------------

@pytest.mark.parametrize("owner", ["--", None])
def test_owner_reason_never_prints_none(owner):
    fields, _ = pair(crm={"owner": owner, "owner_key": None}, cal={"owner": "bo@corp.example", "owner_key": "bo"})
    if owner is None:  # nothing to grade: only the calendar has an organizer
        assert fields.owner.status == "missing"
    else:
        assert fields.owner.status == "compatible"
        assert "'--' could not be matched" in fields.owner.reason
    assert "None" not in fields.owner.reason


def test_owner_reason_without_any_crm_owner_text():
    m = merge_fields(make_event("crm", owner="", owner_key=None), make_event(owner="b@x.io", owner_key="b"), SETTINGS)
    assert "None" not in m[0].owner.reason


def test_different_virtual_links_count_once():
    fields, conflicts = pair(crm={"mode": "virtual", "location": "Zoom - https://zoom.us/j/1",
                                  "meeting_link": "https://zoom.us/j/1"},
                             cal={"mode": "virtual", "location": "Zoom - https://zoom.us/j/2",
                                  "meeting_link": "https://zoom.us/j/2"})
    assert conflict_tuples(conflicts) == [("meeting_link", "low")]
    assert conflicts[0].related_fields == ["location"]
    assert fields.location.status == "conflict"
    assert fields.location.reason == "follows from the meeting link difference"


def test_different_virtual_platforms_without_links():
    _, conflicts = pair(crm={"mode": "virtual", "location": "Zoom"},
                        cal={"mode": "virtual", "location": "Microsoft Teams"})
    assert conflict_tuples(conflicts) == [("location", "low")]
    assert conflicts[0].related_fields == []


def test_virtual_meeting_with_a_physical_location_is_graded_as_a_place():
    # Both records say virtual, but one location names an office: not a "different virtual platform".
    _, conflicts = pair(crm={"mode": "virtual", "location": "NYC Office"},
                        cal={"mode": "virtual", "location": "Zoom - https://zoom.us/j/1"})
    assert conflict_tuples(conflicts) == [("location", "high")]
    assert "different places" in conflicts[0].message
    assert "room/floor" not in conflicts[0].message  # the URL's meeting id is not a floor number


def test_digits_inside_a_url_are_not_room_identifiers():
    # Regression: the meeting id in a Zoom URL used to be read as a room number, so an office floor vs a
    # Zoom link was reported as "different room/floor" instead of "different places".
    _, conflicts = pair(crm={"mode": "virtual", "location": "NYC Office - 30th Floor"},
                        cal={"mode": "virtual", "location": "Zoom - https://zoom.us/j/98765432100"})
    assert conflict_tuples(conflicts) == [("location", "high")]
    assert "different places" in conflicts[0].message
    assert "room/floor" not in conflicts[0].message


def test_two_zoom_urls_without_links_are_a_virtual_platform_difference():
    _, conflicts = pair(crm={"mode": "virtual", "location": "Zoom - https://zoom.us/j/111"},
                        cal={"mode": "virtual", "location": "Zoom - https://zoom.us/j/222"})
    assert conflict_tuples(conflicts) == [("location", "low")]
    assert "different virtual platform or link" in conflicts[0].message


def test_mode_prose_uses_plain_words():
    fields, conflicts = pair(crm={"mode": "in_person", "location": "Room 1"},
                             cal={"mode": "virtual", "location": "Zoom"})
    assert "in person" in conflicts[0].message and "in_person" not in conflicts[0].message
    assert fields.mode.reason == "in person vs virtual"
    assert fields.mode.values.model_dump() == {"crm": "in_person", "calendar": "virtual"}  # values keep the enum


def test_absence_by_design_is_not_applicable():
    fields, conflicts = pair(crm={"mode": "virtual", "location": None}, cal={"mode": "virtual", "location": "Zoom"})
    assert fields.location.status == "missing"
    assert fields.location.reason == "not applicable: CRM records a virtual meeting (no location)"
    fields, conflicts = pair(crm={"mode": "in_person", "location": "Room 1"},
                             cal={"mode": "in_person", "location": "Room 1", "meeting_link": "https://x.io/1"})
    assert fields.meeting_link.reason == "not applicable: CRM records an in-person meeting (no link)"
    assert conflicts == []


def test_single_source_wording():
    crm_only, _ = merge_fields(make_event("crm", title="Budget", client_name="Ann Lee"), None, SETTINGS)
    assert crm_only.title.reason == "only in the CRM (CRM-only meeting)"
    assert crm_only.client_name.reason == "only the CRM records the client"
    assert crm_only.attendees.reason == "not recorded (CRM-only meeting)"
    cal_only, _ = merge_fields(None, make_event(title="Budget", attendees=["a@x.io"]), SETTINGS)
    assert cal_only.title.reason == "only in the calendar (calendar-only meeting)"
    assert cal_only.client_name.reason == "not recorded (calendar-only meeting)"
    assert cal_only.attendees.reason == "only the calendar records attendees"
    # A field the meeting's own system records, but left empty, names that record.
    assert crm_only.notes.reason == "the CRM record has no value"
    assert cal_only.location.reason == "the calendar record has no value"
