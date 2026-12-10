import datetime as dt
from zoneinfo import ZoneInfo

import pytest

from app.normalize.common import (
    as_text,
    email_domain,
    extract_url,
    infer_mode_from_location,
    is_internal_domain,
    is_placeholder,
    map_meeting_type,
    map_status,
    parse_date,
    parse_datetime,
    parse_time,
    person_key_from_email,
    person_key_from_name,
    repair_email,
)

NY = ZoneInfo("America/New_York")


# --- as_text ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("value", "expected"),
    [(None, (None, False)), ("  x ", ("x", False)), ("   ", (None, False)), (7, ("7", False)),
     (True, (None, True)), ([], (None, True)), ({}, (None, True))],
)
def test_as_text(value, expected):
    assert as_text(value) == expected


# --- dates and times -------------------------------------------------------------------------------------------------

def test_parse_date_canonical():
    assert parse_date("2025-03-15") == (dt.date(2025, 3, 15), None)


@pytest.mark.parametrize(("raw", "fmt"), [("03-15/2025", "%m-%d/%Y"), ("03/15/2025", "%m/%d/%Y")])
def test_parse_date_fallbacks(raw, fmt):
    assert parse_date(raw) == (dt.date(2025, 3, 15), fmt)


@pytest.mark.parametrize("raw", ["15/03/2025", "garbage", "2025-02-30", ""])
def test_parse_date_rejects_day_first_and_junk(raw):
    assert parse_date(raw) == (None, None)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("14:00", (dt.time(14, 0), True)), ("9:30", (dt.time(9, 30), False)),
     ("14:00:30", (dt.time(14, 0, 30), False)), ("25:00", (None, False)), ("2pm", (None, False))],
)
def test_parse_time(raw, expected):
    assert parse_time(raw) == expected


def test_utc_after_dst_start_is_edt():
    parsed = parse_datetime("2025-03-13T19:00:00Z", NY)
    assert parsed.value.hour == 15
    assert parsed.value.utcoffset() == dt.timedelta(hours=-4)
    assert parsed.explicit_zone and parsed.canonical
    assert parsed.date == dt.date(2025, 3, 13)


def test_utc_before_dst_start_is_est():
    parsed = parse_datetime("2025-03-07T19:00:00Z", NY)
    assert parsed.value.hour == 14
    assert parsed.value.utcoffset() == dt.timedelta(hours=-5)


def test_naive_timestamp_is_business_wall_time():
    parsed = parse_datetime("2025-03-14T20:00", NY)
    assert (parsed.value.hour, parsed.value.minute) == (20, 0)
    assert parsed.value.tzinfo == NY
    assert not parsed.explicit_zone
    assert not parsed.canonical


def test_explicit_offset_is_converted_and_canonical():
    parsed = parse_datetime("2025-03-14T20:00:00+00:00", NY)
    assert parsed.explicit_zone and parsed.canonical
    assert parsed.value.hour == 16


def test_date_only_timestamp():
    parsed = parse_datetime("2025-03-14", NY)
    assert parsed.value is None and parsed.date_only
    assert parsed.date == dt.date(2025, 3, 14)


@pytest.mark.parametrize("raw", ["garbage", "2025-13-01T10:00:00", ""])
def test_unparseable_timestamp(raw):
    assert parse_datetime(raw, NY) == (None, False, False, False, None)


# --- emails and people -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("raj.patel[at]atlasvc.com", ("raj.patel@atlasvc.com", "repaired")),
        ("a (at) b (dot) com", ("a@b.com", "repaired")),
        ("external-guests", ("external-guests", "invalid")),
        (" Someone@Example.com ", ("someone@example.com", "ok")),
        ("broken[at]", ("broken[at]", "invalid")),
    ],
)
def test_repair_email(raw, expected):
    assert repair_email(raw) == expected


def test_domains():
    assert email_domain("a@Sub.Corp.com") == "sub.corp.com"
    assert is_internal_domain("corp.com", ["corp.com"])
    assert is_internal_domain("mail.corp.com", ["corp.com"])
    assert not is_internal_domain("notcorp.com", ["corp.com"])


@pytest.mark.parametrize(
    ("name", "key"),
    [("Kevin O'Brien", "kevin.obrien"), ("José Núñez", "jose.nunez"), ("Mary-Jane Smith", "mary.jane.smith"),
     ("Ann O\u2019Neil", "ann.oneil"), ("", None), (None, None), ("  --  ", None)],
)
def test_person_key_from_name(name, key):
    assert person_key_from_name(name) == key


def test_person_key_from_email_strips_tag():
    assert person_key_from_email("kevin.obrien+x@pinnaclegp.com") == "kevin.obrien"


@pytest.mark.parametrize(("value", "expected"), [("Multiple", True), (" tbd ", True), ("David Park", False),
                                                 (None, False)])
def test_is_placeholder(value, expected):
    assert is_placeholder(value) is expected


# --- location, status, meeting type ----------------------------------------------------------------------------------

@pytest.mark.parametrize(
    ("location", "mode"),
    [
        ("Zoom - https://zoom.us/j/1", "virtual"),
        ("Microsoft Teams", "virtual"),
        ("Virtual - Microsoft Teams", "virtual"),
        ("https://meet.example.com/abc", "virtual"),
        ("Conference Room B", "in_person"),
        ("Meeting Room 2", "in_person"),
        ("Steamteams Cafe", "in_person"),  # word boundary: no accidental "teams" match
        (None, "unknown"),
        ("  ", "unknown"),
    ],
)
def test_infer_mode_from_location(location, mode):
    assert infer_mode_from_location(location) == mode


def test_extract_url():
    assert extract_url("Zoom - https://zoom.us/j/1 (pw 2)") == "https://zoom.us/j/1"
    assert extract_url("Room 4") is None
    assert extract_url(None) is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Completed", ("confirmed", "completed", True)),
        ("Scheduled", ("confirmed", None, True)),
        ("confirmed", ("confirmed", None, True)),
        ("Tentative", ("tentative", None, True)),
        ("Canceled", ("cancelled", None, True)),
        ("CANCELLED", ("cancelled", None, True)),
        ("postponed", ("unknown", None, False)),
    ],
)
def test_map_status(raw, expected):
    assert map_status(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("In-Person", ("in_person", False, True)),
        ("in person", ("in_person", False, True)),
        ("Virtual", ("virtual", False, True)),
        ("Internal", (None, True, True)),
        ("Workshop", (None, False, False)),
    ],
)
def test_map_meeting_type(raw, expected):
    assert map_meeting_type(raw) == expected


# --- regressions -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("raw", ["\u0661\u0662:\u0660\u0660", "\u0661\u0662:00"])
def test_parse_time_rejects_non_ascii_digits(raw):
    assert parse_time(raw) == (None, False)


@pytest.mark.parametrize("raw", ["\u0662\u0660\u0662\u0665-03-15", "\u0660\u0663/15/2025"])
def test_parse_date_rejects_non_ascii_digits(raw):
    assert parse_date(raw) == (None, None)


def test_extract_url_drops_trailing_punctuation():
    assert extract_url("see (https://zoom.us/j/1).") == "https://zoom.us/j/1"
    assert extract_url('link: "https://zoom.us/j/1?pwd=x",') == "https://zoom.us/j/1?pwd=x"


@pytest.mark.parametrize("raw", ["9999-12-31T23:59:59", "0001-01-01T00:00:00+14:00"])
def test_parse_datetime_out_of_range_is_unparseable(raw):
    assert parse_datetime(raw, NY).value is None


def test_parse_datetime_year_one_in_tokyo_is_unparseable():
    # Representable as Tokyo wall time, but its UTC equivalent falls before year 1.
    assert parse_datetime("0001-01-01T00:00:00", ZoneInfo("Asia/Tokyo")).value is None


def test_person_key_drops_letters_without_ascii_form():
    assert person_key_from_name("\u00d8ystein Berg") == "ystein.berg"
    assert person_key_from_name("\u738b\u5c0f\u660e") is None
