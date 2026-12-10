from pathlib import Path

import pytest

from app.config import DEFAULT_DATA_DIR, DEFAULT_FRONTEND_DIST, Settings, get_settings


def test_defaults_match_readme_table():
    s = Settings.from_env({})
    assert s.business_tz == "America/New_York"
    assert s.match_threshold == 0.55
    assert s.match_date_window_days == 1
    assert s.time_conflict_tolerance_min == 15
    assert s.internal_domains == ("firma.com",)
    assert s.crm_data_path == DEFAULT_DATA_DIR / "crm_events.json"
    assert s.calendar_data_path == DEFAULT_DATA_DIR / "calendar_events.json"
    assert s.tz.key == "America/New_York"


def test_default_paths_exist():
    s = Settings()
    assert s.crm_data_path.is_file()
    assert s.calendar_data_path.is_file()


@pytest.mark.parametrize(
    ("var", "value", "attr", "expected"),
    [
        ("BUSINESS_TZ", "Europe/London", "business_tz", "Europe/London"),
        ("MATCH_THRESHOLD", "0.7", "match_threshold", 0.7),
        ("MATCH_DATE_WINDOW_DAYS", "3", "match_date_window_days", 3),
        ("TIME_CONFLICT_TOLERANCE_MIN", "0", "time_conflict_tolerance_min", 0),
        ("INTERNAL_DOMAINS", "corp.example", "internal_domains", ("corp.example",)),
        ("CRM_DATA_PATH", "/tmp/crm.json", "crm_data_path", Path("/tmp/crm.json")),
        ("CALENDAR_DATA_PATH", "/tmp/cal.json", "calendar_data_path", Path("/tmp/cal.json")),
    ],
)
def test_each_env_var_overrides_its_default(var, value, attr, expected):
    assert getattr(Settings.from_env({var: value}), attr) == expected


def test_blank_env_var_keeps_default():
    assert Settings.from_env({"MATCH_THRESHOLD": "  "}).match_threshold == 0.55
    assert Settings.from_env({"BUSINESS_TZ": ""}).business_tz == "America/New_York"
    assert Settings.from_env({"FRONTEND_DIST": ""}).frontend_dist == Settings().frontend_dist


def test_frontend_dist_defaults_to_the_build_if_present(tmp_path):
    expected = DEFAULT_FRONTEND_DIST if DEFAULT_FRONTEND_DIST.is_dir() else None
    assert Settings().frontend_dist == expected
    assert Settings.from_env({"FRONTEND_DIST": str(tmp_path)}).frontend_dist == tmp_path


def test_internal_domains_are_trimmed_lowercased_and_empties_dropped():
    assert Settings.from_env({"INTERNAL_DOMAINS": " Firma.com, other.io ,"}).internal_domains == (
        "firma.com",
        "other.io",
    )


def test_unknown_time_zone_is_rejected_with_variable_name():
    with pytest.raises(ValueError, match="BUSINESS_TZ"):
        Settings.from_env({"BUSINESS_TZ": "Mars/Base"})


@pytest.mark.parametrize("value", ["abc", "1.5", "-0.1", "nan"])
def test_bad_match_threshold_is_rejected(value):
    with pytest.raises(ValueError, match="MATCH_THRESHOLD"):
        Settings.from_env({"MATCH_THRESHOLD": value})


@pytest.mark.parametrize("var", ["MATCH_DATE_WINDOW_DAYS", "TIME_CONFLICT_TOLERANCE_MIN"])
@pytest.mark.parametrize("value", ["-1", "two", "1.5"])
def test_bad_integers_are_rejected(var, value):
    with pytest.raises(ValueError, match=var):
        Settings.from_env({var: value})


def test_get_settings_reads_process_environment(monkeypatch):
    get_settings.cache_clear()
    monkeypatch.setenv("BUSINESS_TZ", "UTC")
    try:
        assert get_settings().business_tz == "UTC"
    finally:
        get_settings.cache_clear()


def test_empty_internal_domains_are_rejected():
    with pytest.raises(ValueError, match="INTERNAL_DOMAINS"):
        Settings.from_env({"INTERNAL_DOMAINS": ",,"})


def test_time_zone_name_must_match_exactly():
    with pytest.raises(ValueError, match="BUSINESS_TZ"):
        Settings.from_env({"BUSINESS_TZ": "utc"})
    assert Settings.from_env({"BUSINESS_TZ": "UTC"}).tz.key == "UTC"
