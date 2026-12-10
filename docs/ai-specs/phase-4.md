# PHASE 4 SPEC (from Planner) — P3 fix-ups + REST API

Phase 3 APPROVED (all 6 implementer deviations accepted). Do section A first — they change user-visible text, so they must land before the UI pins anything.

## A. Phase 3 fix-ups
| ID | Decision | Test |
|---|---|---|
| P3-B1 | grade_owner never prints "None": if owner_key is None use the owner display text if any, else "the CRM owner could not be identified" | owner '--' (or any text with no key) → reason contains no "None" |
| P3-G1 | Each disagreement counted once: when both sides virtual and meeting_link conflicts, location gets NO own Conflict; the meeting_link Conflict carries related_fields=["location"]; location status conflict with reason "follows from the meeting link difference". If links agree or one is absent, B.4 step 5 (virtual-vs-virtual low) still applies | Both Zoom with different URLs → exactly 1 Conflict (meeting_link, low); "Zoom" vs "Microsoft Teams" without links → 1 Conflict (location, low) |
| Q1 | Prose uses human words: "in person", "virtual", "unknown"; enum values unchanged in value/values. Single helper human_mode() | 1002 mode conflict message contains "in person", not "in_person" |
| Q2 | Match reason "same location" when locations equal; "one contains the other" only for real containment | 1016/A17 reason contains "same location" |
| Q3 | Absence expected by design → status stays missing, reason says not applicable: virtual side without location → "not applicable: CRM records a virtual meeting (no location)"; in-person side without link → "not applicable: CRM records an in-person meeting (no link)" (side name per actual side). Not an issue, not a conflict | 1007 location reason starts "not applicable"; 1002 meeting_link reason starts "not applicable" |
| Q4 | Single-source wording: "not recorded (calendar-only meeting)", "not recorded (CRM-only meeting)", "only the calendar records attendees", "only the CRM records the client" | spot-check one crm_only and one calendar_only meeting |
| Q5 | Deferred to P7 (README notes CRM-1009 "rescheduled to 3/26" shown verbatim, not interpreted) | — |
| §10 | One line each for P3 deviations 1–6 (line 6: unrecognised status like "Postponed" treated as absent → other source's status shown; known limitation); plus one line each for G1 and Q3 | — |
| Doc | FieldValue.values OpenAPI description (Field(description=...)): for start, a side whose time is unknown carries a bare date YYYY-MM-DD; otherwise ISO-8601 with offset | /openapi.json contains the text |
If a fix-up changes golden text, update those tests. Golden STRUCTURE (conflicts, severities, counts) must NOT change.

## B. PHASE 4: REST API

### B.1 Files
backend/app/store.py (MeetingStore: thread-safe, atomic swap, keeps last good)
backend/app/api/__init__.py
backend/app/api/routes.py (APIRouter(prefix="/api"))
backend/app/api/schemas.py (API-only: MeetingSummary, MeetingList, Health, SourceKey)
backend/app/main.py (create_app() factory + module-level app)
backend/tests/test_api.py, backend/tests/test_store.py
No new deps. NO CORS — Vite proxies /api → :8000 in dev (P5); single origin in P6. Document in docstring (README later).

### B.2 store.py
```python
@dataclass(frozen=True)
class Snapshot:
    meetings: tuple[UnifiedMeeting, ...]
    by_id: Mapping[str, UnifiedMeeting]
    report: SyncReport
class MeetingStore:
    def __init__(self, settings: Settings): ...
    def sync(self) -> SyncReport              # run_pipeline(settings, now=datetime.now(UTC)) → build Snapshot → swap
    @property
    def snapshot(self) -> Snapshot | None     # None until first successful sync
    @property
    def last_error(self) -> str | None        # message of most recent failed sync; cleared on success
    @property
    def last_sync_at(self) -> dt.datetime | None
```
_sync_lock (threading.Lock) serializes syncs (second caller waits); pipeline runs OUTSIDE any lock readers take. Swap = single reference assignment of an immutable Snapshot; readers grab self._snapshot once per request. On failure (AdapterError, RuntimeError, ValueError, OSError): keep previous snapshot, set last_error = "<ExceptionType>: <message>", logger.exception, re-raise as SyncFailed(message) (Exception subclass defined in store.py). Successful sync logs one INFO line with counts.

### B.3 api/schemas.py
```python
class SourceKey(BaseModel): system: Source; id: str
class MeetingSummary(BaseModel):            # list row, no raw/fields
    id: str
    match_status: Literal["matched","crm_only","calendar_only"]
    date: dt.date | None; start: dt.datetime | None; end: dt.datetime | None
    title: str | None; status: CanonicalStatus
    client_name: str | None; client_company: str | None; owner: str | None
    mode: Mode | None; location: str | None
    confidence: float | None
    conflict_count: int; max_severity: Literal["high","low"] | None
    issue_count: int; duplicate_count: int
    sources: list[SourceKey]
    @classmethod
    def from_meeting(cls, m: UnifiedMeeting) -> "MeetingSummary"   # from m.fields.*.value / top-level
class MeetingList(BaseModel): items: list[MeetingSummary]; total: int   # total after filtering
class Health(BaseModel):
    status: Literal["ok","degraded"]          # degraded = no snapshot OR last sync failed
    meetings: int                              # 0 if no snapshot
    last_sync_at: dt.datetime | None
    last_error: str | None
```
Field(description=...) on every non-obvious model/field (becomes /docs and the generated TS types).

### B.4 Routes (api/routes.py)
Every route: response_model, tags, summary, explicit operation_id (P5 client names derive from them). Plain `def` routes (threadpool). Store via dependency get_store(request) -> request.app.state.store.
| Method/path | operation_id | Response | Behaviour |
|---|---|---|---|
| GET /api/health | health | Health | always 200 |
| GET /api/meetings | listMeetings | MeetingList | 503 if no snapshot; filters below; pipeline order (date, start) |
| GET /api/meetings/{meeting_id} | getMeeting | UnifiedMeeting | 404 {"detail": "Meeting '<id>' not found"}; 503 if no snapshot |
| GET /api/sync-report | getSyncReport | SyncReport | 503 if no snapshot |
| POST /api/sync | runSync | SyncReport | re-reads sources; 200 new report; on SyncFailed → 503 {"detail": "Sync failed: <msg>. The previous data is still being served."} |
503 no-snapshot detail: "No successful sync yet: <last_error or 'not run'>".
List filters (optional, AND-combined; invalid enum → FastAPI 422):
| Param | Type | Semantics |
|---|---|---|
| source | Literal["crm","calendar","both"] | crm→crm_only, calendar→calendar_only, both→matched |
| has_conflicts | bool | len(conflicts)>0 == value |
| severity | Literal["high","low"] | ≥1 conflict with that severity |
| has_issues | bool | len(issues)>0 == value |
| issue_code | IssueCode | ≥1 issue with that code |
| status | CanonicalStatus | top-level shown status |
| date_from, date_to | dt.date | inclusive on meeting.date; dateless excluded when either bound set; date_from > date_to → 422 with clear detail |
| q | str (stripped, max 200) | casefold substring over: both title values, both notes values, client_name/client_company/owner/location values (both sides), attendees, meeting id, source ids AND duplicate ids; empty q ignored |
Filtering in a pure function filter_meetings(meetings, params) -> list[UnifiedMeeting] (routes.py or api/filters.py), unit-testable without HTTP.

### B.5 main.py
```python
def create_app(settings: Settings | None = None, *, sync_on_startup: bool = True) -> FastAPI
app = create_app()   # for `uvicorn app.main:app`
```
lifespan: MeetingStore(settings or get_settings()) → app.state.store, app.state.settings; if sync_on_startup: store.sync(), catch SyncFailed — app STILL STARTS (degraded) so /api/health explains. Metadata: title="Event Sync Service", 1–2 sentence description, version="0.1.0". Don't configure logging globally at import time (basicConfig only under __main__ or uvicorn defaults). GET / (include_in_schema=False) → RedirectResponse("/docs") (P6 replaces with SPA). P6 hook: def mount_frontend(app: FastAPI, dist_dir: Path | None) -> None — body just returns in P4; docstring says P6 serves index.html + assets without shadowing /api and /docs; create_app calls it with None. /api prefix and /docs must never be shadowed.
Dev server (Git Bash): `cd backend && .venv/Scripts/python -m uvicorn app.main:app --reload` → http://localhost:8000/docs

### B.6 Tests — TestClient(create_app(Settings.from_env({}))) inside `with` (so lifespan runs)
test_store.py: sync() → snapshot with 24 meetings, last_error None; failing sync keeps old snapshot + sets last_error (copy data to tmp_path, settings pointing at copies, sync, corrupt CRM copy, sync again → SyncFailed); restoring then syncing clears last_error; swap atomic (snapshot object read before a sync unchanged afterwards).
test_api.py (real data, exact):
| Request | Expect |
|---|---|
| GET /api/health | 200 {"status":"ok","meetings":24,...}, last_error null |
| GET /api/meetings | total 24; first item = 1001/A1 meeting (2025-03-10), last = CRM-1020 (2025-04-02); all MeetingSummary keys present |
| ?source=both / crm / calendar | 17 / 3 / 4 |
| ?has_conflicts=true / false | 6 / 18 |
| ?severity=high / low | 5 / 1 |
| ?has_issues=true | 9 (DATA_FINDINGS §3 meetings 4, 7, 8, 9, 11, 13, 17, 19, 22) |
| ?issue_code=MISSING_FIELD / EMAIL_INVALID / POSSIBLE_DUPLICATE | 4 / 1 / 1 |
| ?status=cancelled / tentative / confirmed | 1 / 3 (CRM-1010, CRM-1020, CAL-A11) / 20 |
| ?q=meridian | 2 (1001/A1, 1007/A8) |
| ?q=pinnacle | 2 (1005/A6, 1017/A20 via pinnaclegp.com attendee) |
| ?q=CAL-A5 | 1 (via duplicate) |
| ?q=zzzz | total 0, items [] |
| ?date_from=2025-03-25&date_to=2025-03-26 | 3 |
| ?source=both&has_conflicts=true | 6 |
| ?source=calendar&has_issues=true | 1 (CAL-A11) |
| ?source=foo | 422 |
| ?date_from=2025-04-01&date_to=2025-03-01 | 422 |
| GET /api/meetings/{id of CRM-1004} (find via q=CRM-1004) | 200; conflicts[0].field=="start", high; fields.start.value=="2025-03-13T15:00:00-04:00", source "calendar"; sources[0].created_at parses to aware UTC; issue codes == ["TIMEZONE_EXPLICIT"] |
| GET /api/meetings/{id of CRM-1005} | duplicates[0].id=="CAL-A5", raw present |
| GET /api/meetings/mtg_0000000000 | 404 exact detail |
| GET /api/sync-report | counts == P3 counts line; issue_counts exact; settings.business_tz=="America/New_York"; assumptions non-empty |
| POST /api/sync | 200; same counts; meeting id set unchanged; generated_at ≥ previous |
| POST sync with corrupted data (tmp copies) | 503, detail contains "previous data"; GET /api/meetings still 24; health degraded with last_error |
| App started with missing CRM file | startup ok; health 200 degraded; /api/meetings and /api/sync-report 503 |
| GET /openapi.json | schemas include UnifiedMeeting, FieldValue, Conflict, SyncReport, MeetingSummary, MeetingList, Health; operationIds exactly {health, listMeetings, getMeeting, getSyncReport, runSync} |
| GET / | redirect to /docs (follow_redirects=False → 307) |
| JSON round-trip | start values carry -04:00/-05:00; created_at and generated_at UTC (Z or +00:00) |
Plus filter_meetings unit tests on 2–3 hand-built meetings (AND combination, dateless meetings).
Reference counts line: {'crm_records': 20, 'calendar_records': 22, 'meetings': 24, 'matched': 17, 'crm_only': 3, 'calendar_only': 4, 'superseded': 1, 'conflicts_high': 5, 'conflicts_low': 1, 'issues': 13}

### B.7 PLAN §10 entries
List returns MeetingSummary (MeetingList wrapper), detail full UnifiedMeeting; added filters severity, issue_code, date_from/date_to; q coverage as B.4; failed sync keeps serving last good data (503 on sync, degraded health); startup survives failed first sync; no CORS (Vite proxy dev, single origin Docker); explicit operation_ids.

### B.8 Commands (Git Bash, from backend/)
```bash
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m uvicorn app.main:app --port 8000      # separate terminal / background
curl -s localhost:8000/api/health
curl -s "localhost:8000/api/meetings?has_conflicts=true" | py -c "import sys,json; d=json.load(sys.stdin); print(d['total'], [(m['sources'], m['max_severity']) for m in d['items']])"
curl -s -X POST localhost:8000/api/sync | py -c "import sys,json; print(json.load(sys.stdin)['counts'])"
curl -s -o /dev/null -w "%{http_code}\n" localhost:8000/api/meetings/nope     # 404
```
Stop the server afterwards.

## C. Tester checklist (Phase 4)
1. P3 fix-ups: B1 no "None"; G1 one conflict for link difference with related_fields; Q1–Q4 wording tests; §10 lines; OpenAPI note on values. Golden counts/structure unchanged.
2. Full pytest -q green, no skips; earlier phases pass.
3. All B.6 rows pass (spot-check several by hand with curl against a live server).
4. Live server starts with the documented command; /docs renders; Swagger "Try it out" on list and sync.
5. Failure behaviour: corrupt a COPY of the data (never real data/), point env vars at it: sync → 503, old data still served, health degraded; restore + sync recovers.
6. Startup-failure path (missing file) → degraded health, data endpoints 503, no crash.
7. /openapi.json: five operationIds; all model schemas; descriptions on FieldValue, MeetingSummary, filter params.
8. Code review: no business logic in routes (filtering pure + tested); atomic store swap, serialized sync; no global mutable state beyond app.state; create_app factory usable in tests; /api prefix leaves room for P6 static; 3.12-safe.
9. test_no_hardcoding passes; data/ sha256 unchanged.
10. PLAN §10 contains B.7 entries.
11. Report: test count, curl outputs, deviations with reasons, notes for P5 incl. an excerpt of OpenAPI component names.
