"""The REST API against the provided data, plus failure modes on copies of it."""

from __future__ import annotations

import dataclasses
import datetime as dt
import shutil

import pytest
from fastapi.testclient import TestClient

from app.api.filters import MeetingFilters, filter_meetings
from app.api.schemas import MeetingSummary
from app.config import Settings
from app.main import create_app
from app.models import IssueCode
from app.reconcile import run_pipeline

EXPECTED_COUNTS = {
    "crm_records": 20, "calendar_records": 22, "meetings": 24, "matched": 17, "crm_only": 3, "calendar_only": 4,
    "superseded": 1, "conflicts_high": 5, "conflicts_low": 1, "issues": 13,
}


@pytest.fixture(scope="module")
def client():
    # The API on its own; serving the built frontend is covered by test_frontend_mount.py.
    settings = dataclasses.replace(Settings.from_env({}), frontend_dist=None)
    with TestClient(create_app(settings)) as c:
        yield c


def total(client: TestClient, query: str) -> int:
    response = client.get(f"/api/meetings?{query}")
    assert response.status_code == 200, response.text
    return response.json()["total"]


def meeting_id_of(client: TestClient, source_id: str) -> str:
    (item,) = client.get("/api/meetings", params={"q": source_id}).json()["items"]
    return item["id"]


def source_ids(item: dict) -> list[str]:
    return [s["id"] for s in item["sources"]]


def assert_no_paths(text: str) -> None:
    """Client-facing text must name files, not reveal the server's directory layout."""
    for fragment in (":\\", "/Users", "/home", "/tmp"):
        assert fragment not in text, text


# --- health and list -------------------------------------------------------------------------------------------------

def test_health(client):
    body = client.get("/api/health").json()
    assert (body["status"], body["meetings"], body["last_error"]) == ("ok", 24, None)
    assert body["last_sync_at"] is not None


def test_list_all(client):
    body = client.get("/api/meetings").json()
    assert body["total"] == len(body["items"]) == 24
    first, last = body["items"][0], body["items"][-1]
    assert (source_ids(first), first["date"]) == (["CRM-1001", "CAL-A1"], "2025-03-10")
    assert (source_ids(last), last["date"]) == (["CRM-1020"], "2025-04-02")
    assert set(first) == set(MeetingSummary.model_fields)


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ("source=both", 17), ("source=crm", 3), ("source=calendar", 4),
        ("has_conflicts=true", 6), ("has_conflicts=false", 18),
        ("severity=high", 5), ("severity=low", 1),
        ("has_issues=true", 9),
        ("issue_code=MISSING_FIELD", 4), ("issue_code=EMAIL_INVALID", 1), ("issue_code=POSSIBLE_DUPLICATE", 1),
        ("status=cancelled", 1), ("status=tentative", 3), ("status=confirmed", 20),
        ("q=meridian", 2), ("q=pinnacle", 2), ("q=CAL-A5", 1), ("q=zzzz", 0), ("q=%20%20", 24),
        ("date_from=2025-03-25&date_to=2025-03-26", 3),
        ("source=both&has_conflicts=true", 6),
        ("source=calendar&has_issues=true", 1),
    ],
)
def test_list_filters(client, query, expected):
    assert total(client, query) == expected


def test_filter_results_name_the_right_meetings(client):
    def ids(query: str) -> list[list[str]]:
        return [source_ids(i) for i in client.get(f"/api/meetings?{query}").json()["items"]]

    assert ids("status=tentative") == [["CAL-A11"], ["CRM-1010"], ["CRM-1020"]]
    assert ids("q=pinnacle") == [["CRM-1005", "CAL-A6"], ["CRM-1017", "CAL-A20"]]
    assert ids("q=CAL-A5") == [["CRM-1005", "CAL-A6"]]
    assert ids("source=calendar&has_issues=true") == [["CAL-A11"]]
    summary = client.get("/api/meetings?severity=low").json()["items"][0]
    assert (summary["max_severity"], summary["conflict_count"], summary["location"]) == ("low", 1,
                                                                                       "The Palm Restaurant")


@pytest.mark.parametrize("query", ["source=foo", "date_from=2025-04-01&date_to=2025-03-01", "severity=medium",
                                   "issue_code=NOPE", "q=" + "x" * 201])
def test_invalid_filters_are_422(client, query):
    response = client.get(f"/api/meetings?{query}")
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list)  # one shape for every 422
    if "date_from" in query:
        assert detail[0]["loc"] == ["query", "date_to"]
        assert detail[0]["msg"] == "date_to must be on or after date_from"


# --- detail ----------------------------------------------------------------------------------------------------------

def test_meeting_detail(client):
    body = client.get(f"/api/meetings/{meeting_id_of(client, 'CRM-1004')}").json()
    assert (body["conflicts"][0]["field"], body["conflicts"][0]["severity"]) == ("start", "high")
    assert body["fields"]["start"]["value"] == "2025-03-13T15:00:00-04:00"
    assert body["fields"]["start"]["source"] == "calendar"
    created = dt.datetime.fromisoformat(body["sources"][0]["created_at"])
    assert created.utcoffset() == dt.timedelta(0)
    assert [i["code"] for i in body["issues"]] == ["TIMEZONE_EXPLICIT"]


def test_meeting_detail_includes_duplicates(client):
    body = client.get(f"/api/meetings/{meeting_id_of(client, 'CRM-1005')}").json()
    assert body["duplicates"][0]["id"] == "CAL-A5"
    assert body["duplicates"][0]["raw"]["event_id"] == "CAL-A5"


def test_unknown_meeting_is_404(client):
    response = client.get("/api/meetings/mtg_0000000000")
    assert response.status_code == 404
    assert response.json() == {"detail": "Meeting 'mtg_0000000000' not found"}


def test_datetimes_round_trip_with_offsets(client):
    body = client.get(f"/api/meetings/{meeting_id_of(client, 'CRM-1001')}").json()
    assert body["start"].endswith("-04:00")
    assert body["fields"]["start"]["value"].endswith("-04:00")
    report = client.get("/api/sync-report").json()
    assert report["generated_at"].endswith(("Z", "+00:00"))


# --- sync ------------------------------------------------------------------------------------------------------------

def test_sync_report(client):
    report = client.get("/api/sync-report").json()
    assert report["counts"] == EXPECTED_COUNTS
    assert report["issue_counts"] == {
        "DATE_REPAIRED": 1, "EMAIL_INVALID": 1, "EMAIL_REPAIRED": 1, "FORMAT_INCONSISTENT": 1, "MISSING_FIELD": 6,
        "PLACEHOLDER_VALUE": 1, "POSSIBLE_DUPLICATE": 1, "TIMEZONE_EXPLICIT": 1,
    }
    assert report["settings"]["business_tz"] == "America/New_York"
    assert report["settings"]["crm_data_path"] == "crm_events.json"
    assert report["settings"]["calendar_data_path"] == "calendar_events.json"
    assert report["assumptions"]


def test_resync_gives_same_meetings(client):
    before_ids = {i["id"] for i in client.get("/api/meetings").json()["items"]}
    before = client.get("/api/sync-report").json()["generated_at"]
    response = client.post("/api/sync")
    assert response.status_code == 200
    assert response.json()["counts"] == EXPECTED_COUNTS
    assert response.json()["generated_at"] >= before
    assert {i["id"] for i in client.get("/api/meetings").json()["items"]} == before_ids


def test_failed_sync_keeps_serving_previous_data(tmp_path, settings):
    crm, cal = tmp_path / "crm.json", tmp_path / "cal.json"
    shutil.copy(settings.crm_data_path, crm)
    shutil.copy(settings.calendar_data_path, cal)
    app = create_app(Settings.from_env({"CRM_DATA_PATH": str(crm), "CALENDAR_DATA_PATH": str(cal)}))
    with TestClient(app) as c:
        crm.write_text("[1, 2", encoding="utf-8")
        response = c.post("/api/sync")
        assert response.status_code == 503
        assert "previous data" in response.json()["detail"]
        assert c.get("/api/meetings").json()["total"] == 24
        health = c.get("/api/health").json()
        assert health["status"] == "degraded" and health["last_error"].startswith("AdapterError")
        for text in (response.json()["detail"], health["last_error"]):
            assert_no_paths(text)
            assert "crm.json" in text


def test_startup_survives_missing_source(tmp_path):
    with TestClient(create_app(Settings.from_env({"CRM_DATA_PATH": str(tmp_path / "gone.json")}))) as c:
        health = c.get("/api/health")
        assert health.status_code == 200
        assert health.json()["status"] == "degraded" and health.json()["meetings"] == 0
        for path in ("/api/meetings", "/api/sync-report", "/api/meetings/mtg_0000000000"):
            response = c.get(path)
            assert response.status_code == 503
            assert response.json()["detail"].startswith("No successful sync yet: AdapterError")
            assert_no_paths(response.json()["detail"])
        sync = c.post("/api/sync")
        assert sync.status_code == 503
        assert sync.json()["detail"].endswith("No data is available yet.")
        assert "gone.json" in sync.json()["detail"]


# --- app shell -------------------------------------------------------------------------------------------------------

def test_openapi_contract(client):
    spec = client.get("/openapi.json").json()
    schemas = spec["components"]["schemas"]
    assert {"UnifiedMeeting", "FieldValue", "Conflict", "SyncReport", "MeetingSummary", "MeetingList",
            "Health"} <= set(schemas)
    operation_ids = {op["operationId"] for path in spec["paths"].values() for op in path.values()}
    assert operation_ids == {"health", "listMeetings", "getMeeting", "getSyncReport", "runSync"}
    values = schemas["FieldValue"]["properties"]["values"]
    assert "bare date YYYY-MM-DD" in values["description"]
    assert values["$ref"] == "#/components/schemas/SourceValues"
    paths = spec["paths"]
    error_ref = {"$ref": "#/components/schemas/ErrorDetail"}
    assert paths["/api/meetings/{meeting_id}"]["get"]["responses"]["404"]["content"]["application/json"][
        "schema"] == error_ref
    for path, method in [("/api/meetings", "get"), ("/api/meetings/{meeting_id}", "get"),
                         ("/api/sync-report", "get"), ("/api/sync", "post")]:
        assert paths[path][method]["responses"]["503"]["content"]["application/json"]["schema"] == error_ref


def test_root_redirects_to_docs(client):
    response = client.get("/", follow_redirects=False)
    assert (response.status_code, response.headers["location"]) == (307, "/docs")
    assert client.get("/docs").status_code == 200


# --- filter_meetings without HTTP ------------------------------------------------------------------------------------

def test_filter_meetings_combines_with_and():
    meetings, _ = run_pipeline(Settings.from_env({}))
    picked = filter_meetings(meetings, MeetingFilters(source="both", issue_code=IssueCode.MISSING_FIELD))
    assert [[s.id for s in m.sources] for m in picked] == [["CRM-1007", "CAL-A8"], ["CRM-1014", "CAL-A15"]]
    sample = meetings[0]
    dateless = sample.model_copy(update={"date": None})
    assert filter_meetings([dateless], MeetingFilters()) == [dateless]
    assert filter_meetings([dateless], MeetingFilters(date_to=dt.date(2030, 1, 1))) == []
    with pytest.raises(ValueError):
        MeetingFilters(date_from=dt.date(2025, 2, 1), date_to=dt.date(2025, 1, 1))
