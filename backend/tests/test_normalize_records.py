"""Normalization of the provided data: exact issues per record, spot-checked values, and robustness."""

import datetime as dt
import json

import pytest

from app.config import Settings
from app.models import IssueCode, NormalizedEvent, RawRecord
from app.normalize import normalize, normalize_all
from tests.helpers import expects_wrong_type, fuzz_cases, mutate

C = IssueCode

#: Every record with issues, and exactly which codes it has (DATA_FINDINGS §2.1). All other records must have none.
EXPECTED_ISSUES: dict[str, list[IssueCode]] = {
    "CRM-1007": [C.MISSING_FIELD],
    "CRM-1008": [C.DATE_REPAIRED],
    "CRM-1010": [C.MISSING_FIELD],
    "CRM-1017": [C.PLACEHOLDER_VALUE],
    "CAL-A4": [C.TIMEZONE_EXPLICIT],
    "CAL-A11": [C.FORMAT_INCONSISTENT, C.MISSING_FIELD, C.MISSING_FIELD, C.MISSING_FIELD],
    "CAL-A15": [C.MISSING_FIELD],
    "CAL-A16": [C.EMAIL_REPAIRED],
    "CAL-A20": [C.EMAIL_INVALID],
}


def _issues(event: NormalizedEvent, code: IssueCode | None = None):
    return [i for i in event.issues if code is None or i.code == code]


# --- shape -----------------------------------------------------------------------------------------------------------

def test_every_record_normalizes_once(events, raw_crm, raw_cal):
    assert len(events) == 42
    assert set(events) == {r.source_id for r in raw_crm + raw_cal}


def test_raw_is_an_untouched_copy(events, raw_crm, raw_cal):
    for rec in raw_crm + raw_cal:
        assert events[rec.source_id].raw == rec.data
        assert events[rec.source_id].raw is not rec.data


def test_models_serialize_to_json(events):
    for event in events.values():
        json.dumps(event.model_dump(mode="json"))


# --- exact issues ----------------------------------------------------------------------------------------------------

def test_issue_codes_per_record_are_exact(events):
    for source_id, event in events.items():
        expected = sorted(EXPECTED_ISSUES.get(source_id, []))
        assert sorted(i.code for i in event.issues) == expected, source_id


def test_records_without_listed_issues_have_none(events):
    clean = [e for sid, e in events.items() if sid not in EXPECTED_ISSUES]
    assert len(clean) == 42 - len(EXPECTED_ISSUES)
    assert all(e.issues == [] for e in clean)


def test_issue_details(events):
    (missing_time,) = events["CRM-1007"].issues
    assert missing_time.field == "meeting_time"

    (empty_notes,) = events["CRM-1010"].issues
    assert (empty_notes.field, empty_notes.severity) == ("notes", "info")

    (placeholder,) = events["CRM-1017"].issues
    assert placeholder.field == "client_name"

    a11 = events["CAL-A11"]
    assert {i.field for i in _issues(a11, C.FORMAT_INCONSISTENT)} == {"end_time"}
    assert {i.field for i in _issues(a11, C.MISSING_FIELD)} == {"attendees", "location", "description"}

    (cal_location,) = events["CAL-A15"].issues
    assert (cal_location.field, cal_location.severity) == ("location", "info")

    (tz,) = events["CAL-A4"].issues
    assert tz.field == "start_time,end_time"
    assert "15:00" in tz.message

    for event in events.values():
        assert all(i.source == event.source and i.source_id == event.source_id for i in event.issues)


def test_internal_meetings_need_no_client(events):
    for sid in ("CRM-1006", "CRM-1009", "CRM-1013", "CRM-1019"):
        assert events[sid].is_internal is True
        assert _issues(events[sid], C.MISSING_FIELD) == []
        assert events[sid].external_people == []


def test_virtual_meetings_need_no_location(events):
    for sid in ("CRM-1003", "CRM-1014", "CRM-1018"):
        assert events[sid].location is None
        assert not [i for i in events[sid].issues if i.field == "location"]


# --- values ----------------------------------------------------------------------------------------------------------

def _local(event: NormalizedEvent, attr: str = "start") -> tuple[str, int, int]:
    value: dt.datetime = getattr(event, attr)
    return value.tzinfo.key, value.hour, value.minute


def test_time_values(events):
    a4 = events["CAL-A4"]
    assert a4.start.date() == dt.date(2025, 3, 13)
    assert _local(a4) == ("America/New_York", 15, 0)
    assert _local(a4, "end") == ("America/New_York", 16, 30)

    assert _local(events["CRM-1004"]) == ("America/New_York", 14, 0)
    assert events["CRM-1004"].end is None

    assert events["CRM-1008"].date == dt.date(2025, 3, 15)

    c1007 = events["CRM-1007"]
    assert c1007.date == dt.date(2025, 3, 18)
    assert c1007.start is None and c1007.time_known is False


def test_people_values(events):
    a16 = events["CAL-A16"]
    assert "raj.patel@atlasvc.com" in a16.attendees
    assert "raj.patel" in a16.people

    a20 = events["CAL-A20"]
    assert "external-guests" in a20.attendees
    assert "external-guests" not in a20.people
    assert a20.is_internal is False

    c1017 = events["CRM-1017"]
    assert c1017.client_name is None and c1017.client_key is None
    assert c1017.company == "Fund VII Investors"

    c1005 = events["CRM-1005"]
    assert c1005.client_key == "kevin.obrien"
    assert c1005.owner_key == "james.wu"
    assert c1005.people == ["james.wu", "kevin.obrien"]
    assert c1005.external_people == ["kevin.obrien"]

    a6 = events["CAL-A6"]
    assert a6.owner == "james.wu@firma.com" and a6.owner_key == "james.wu"
    assert a6.external_people == ["kevin.obrien", "sandra.mills"]
    assert a6.external_domains == ["pinnaclegp.com"]
    assert a6.is_internal is False

    a3 = events["CAL-A3"]
    assert a3.is_internal is True and a3.external_people == [] and a3.external_domains == []


def test_mode_and_location_values(events):
    assert events["CRM-1002"].mode == "in_person"
    assert events["CRM-1003"].mode == "virtual"
    assert events["CRM-1006"].mode == "in_person"
    assert events["CAL-A2"].mode == "virtual"
    assert events["CAL-A2"].meeting_link == "https://zoom.us/j/98765432100"
    assert events["CAL-A1"].mode == "in_person"
    assert events["CAL-A1"].meeting_link is None
    assert events["CAL-A15"].mode == "unknown"


def test_status_and_recurrence_values(events):
    assert (events["CRM-1001"].status, events["CRM-1001"].status_detail) == ("confirmed", "completed")
    assert events["CRM-1001"].status_raw == "Completed"
    assert events["CRM-1009"].status == "cancelled"
    assert events["CAL-A11"].status == "tentative"
    assert events["CAL-A3"].is_recurring is True
    assert events["CAL-A1"].is_recurring is False
    assert all(e.is_recurring is None for e in events.values() if e.source == "crm")


def test_created_at_is_utc(events):
    for event in events.values():
        assert event.created_at is not None
        assert event.created_at.utcoffset() == dt.timedelta(0)


# --- business time zone ----------------------------------------------------------------------------------------------

def test_business_tz_utc(renormalize):
    events = renormalize(Settings.from_env({"BUSINESS_TZ": "UTC"}))
    assert _local(events["CAL-A4"]) == ("UTC", 19, 0)
    assert _local(events["CRM-1004"]) == ("UTC", 14, 0)


def test_business_tz_los_angeles(renormalize):
    events = renormalize(Settings.from_env({"BUSINESS_TZ": "America/Los_Angeles"}))
    assert _local(events["CAL-A4"]) == ("America/Los_Angeles", 12, 0)


def test_normalization_is_deterministic(settings, renormalize, events):
    again = renormalize(settings)
    assert [e.model_dump(mode="json") for e in again.values()] == [e.model_dump(mode="json") for e in events.values()]


def test_normalize_all_preserves_order(settings, raw_crm, raw_cal):
    records = raw_cal + raw_crm
    assert [e.source_id for e in normalize_all(records, settings)] == [r.source_id for r in records]


# --- robustness ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("sample", "key", "mutation"), fuzz_cases())
def test_fuzz_any_field_value_never_raises(sample: RawRecord, key, mutation, settings):
    event = normalize(mutate(sample, key, mutation), settings)

    assert isinstance(event, NormalizedEvent)
    assert event.source_id == sample.source_id
    event.model_dump(mode="json")
    if expects_wrong_type(key, mutation):
        assert any(i.code == C.VALUE_UNRECOGNIZED and i.field == key for i in event.issues)


@pytest.mark.parametrize(
    ("tz", "value"), [("America/New_York", "9999-12-31T23:59:59"), ("Asia/Tokyo", "0001-01-01T00:00:00")]
)
def test_created_at_outside_utc_range_is_unparseable(tz, value, raw_cal):
    settings = Settings.from_env({"BUSINESS_TZ": tz})
    event = normalize(mutate(raw_cal[0], "created_at", value), settings)
    assert event.created_at is None
    assert [(i.code, i.severity, i.field) for i in event.issues] == [(C.DATE_UNPARSEABLE, "info", "created_at")]


def test_start_outside_range_is_an_error(settings, raw_cal):
    event = normalize(mutate(raw_cal[0], "start_time", "0001-01-01T00:00:00+14:00"), settings)
    assert event.start is None and event.date is None
    (issue,) = _issues(event, C.DATE_UNPARSEABLE)
    assert issue.severity == "error"


def test_crm_start_outside_utc_range_is_unknown(raw_crm):
    settings = Settings.from_env({"BUSINESS_TZ": "America/New_York"})
    rec = mutate(mutate(raw_crm[0], "meeting_date", "9999-12-31"), "meeting_time", "23:30")
    event = normalize(rec, settings)
    assert event.date == dt.date(9999, 12, 31) and event.start is None
    assert [i.code for i in event.issues] == [C.DATE_UNPARSEABLE]


def test_id_problems_are_reported(settings, raw_crm):
    rec = raw_crm[0].model_copy(update={"source_id": "CRM-ROW-0", "id_problem": "missing"})
    (issue,) = _issues(normalize(rec, settings), C.ID_INVALID)
    assert issue.severity == "error" and issue.field == "crm_id"


def test_unparseable_date_is_an_error_and_record_is_kept(settings, raw_crm, raw_cal):
    crm = raw_crm[0].model_copy(update={"data": {**raw_crm[0].data, "meeting_date": "someday"}})
    event = normalize(crm, settings)
    (issue,) = _issues(event, C.DATE_UNPARSEABLE)
    assert issue.severity == "error" and event.date is None and event.start is None

    cal = raw_cal[0].model_copy(update={"data": {**raw_cal[0].data, "end_time": "later"}})
    (issue,) = _issues(normalize(cal, settings), C.DATE_UNPARSEABLE)
    assert issue.severity == "warning"


def test_attendees_as_string_are_split(settings, raw_cal):
    data = {**raw_cal[0].data, "attendees": "a@firma.com; b@client.io, c[at]client.io"}
    event = normalize(raw_cal[0].model_copy(update={"data": data}), settings)
    assert event.attendees == ["a@firma.com", "b@client.io", "c@client.io"]
    assert event.external_domains == ["client.io"]
    assert [i.code for i in event.issues] == [C.EMAIL_REPAIRED]
