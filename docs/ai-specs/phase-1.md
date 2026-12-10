# Phase plan + PHASE 1 SPEC (from Planner agent)

## 0. Phase breakdown
| # | Phase | Exit gate |
|---|---|---|
| P1 | Backend scaffold, config, models, adapters, normalization | All 42 records normalize; exact per-record issue set matches DATA_FINDINGS §2.1; tz/DST correct; fuzz never raises |
| P2 | Dedupe + matcher | A5+A6 grouped (A6 primary), A3/A18 not; exactly the 17 golden pairs; shuffle-invariant; remove A6 → 1005↔A5 |
| P3 | Merge + pipeline (UnifiedMeeting/FieldValue/Conflict/SyncReport, stable IDs) | Full golden: 24 meetings, 5 high + 1 low conflicts, issues per DATA_FINDINGS §3, all 42 ids traceable; BUSINESS_TZ robustness |
| P4 | REST API (store.py, api/routes.py, main.py) | PLAN §5 endpoints; filters/404/re-sync tested; /docs |
| P5 | React frontend (Vite+TS, openapi-typescript schema.ts, list/detail/report, dev proxy) | npm run build + tsc clean; every conflict/issue visible |
| P6 | Single command (multi-stage Dockerfile, compose, SPA served by FastAPI) | docker compose up --build serves UI+API on :8000 |
| P7 | Docs reconciliation (README, PLAN §10, AI_COLLABORATION) | every README command executed; no README claim contradicts code |

Cross-phase rules: no record IDs / client / company names in backend/app/** (tests only); never drop a record; issues[] ≠ conflicts[]; naive times → BUSINESS_TZ; config via README §1 env vars; code must run on Python 3.12 (Docker uses 3.12, local is 3.13); every deviation from PLAN.md → one-line bullet in docs/PLAN.md §10.

## PHASE 1 SPEC

### 1.1 Files
.gitignore (root: .venv/, __pycache__/, *.egg-info/, .pytest_cache/, node_modules/, frontend/dist/, .DS_Store)
backend/pyproject.toml
backend/app/__init__.py (empty)
backend/app/config.py
backend/app/models.py
backend/app/ingest/__init__.py (empty), backend/app/ingest/adapters.py
backend/app/normalize/__init__.py (exports normalize, normalize_all), common.py, crm.py, calendar.py
backend/tests/conftest.py, test_config.py, test_adapters.py, test_normalize_common.py, test_normalize_records.py
NOT this phase: main.py, store.py, reconcile/, api/. Do NOT modify data/*.json.

### 1.2 pyproject.toml
setuptools build (requires setuptools>=68, build-backend setuptools.build_meta). name="event-sync-service", version 0.1.0, requires-python ">=3.12". deps: fastapi>=0.115, uvicorn[standard]>=0.30, pydantic>=2.7, tzdata>=2024.1. [project.optional-dependencies] dev = ["pytest>=8", "httpx>=0.27"]. [tool.setuptools.packages.find] include=["app*"]. [tool.pytest.ini_options] testpaths=["tests"], pythonpath=["."].

### 1.3 app/config.py
```python
@dataclass(frozen=True)
class Settings:
    business_tz: str = "America/New_York"
    match_threshold: float = 0.55
    match_date_window_days: int = 1
    time_conflict_tolerance_min: int = 15
    internal_domains: tuple[str, ...] = ("firma.com",)
    crm_data_path: Path = DEFAULT_DATA_DIR / "crm_events.json"
    calendar_data_path: Path = DEFAULT_DATA_DIR / "calendar_events.json"
    @property
    def tz(self) -> ZoneInfo: ...
    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Settings": ...  # None -> os.environ
def get_settings() -> Settings  # lru_cache, from_env(os.environ)
```
DEFAULT_DATA_DIR = Path(__file__).resolve().parents[2] / "data". Env vars: BUSINESS_TZ, MATCH_THRESHOLD, MATCH_DATE_WINDOW_DAYS, TIME_CONFLICT_TOLERANCE_MIN, INTERNAL_DOMAINS (comma-separated; strip, lowercase, drop empties), CRM_DATA_PATH, CALENDAR_DATA_PATH. Validation in from_env: invalid tz (must load via ZoneInfo), non-numeric, threshold outside [0,1], negative ints → ValueError naming the env var.

### 1.4 app/models.py (P1 subset)
Gotcha: use `import datetime as dt` and annotate dt.date / dt.datetime (field named `date` clashes).
```python
Source = Literal["crm","calendar"]; Mode = Literal["virtual","in_person","unknown"]
CanonicalStatus = Literal["confirmed","tentative","cancelled","unknown"]; Severity = Literal["info","warning","error"]
class IssueCode(StrEnum): DATE_REPAIRED, DATE_UNPARSEABLE, TIMEZONE_EXPLICIT, FORMAT_INCONSISTENT, EMAIL_REPAIRED, EMAIL_INVALID, PLACEHOLDER_VALUE, MISSING_FIELD, VALUE_UNRECOGNIZED, ID_INVALID, POSSIBLE_DUPLICATE  # value == name
class Issue(BaseModel): code: IssueCode; severity: Severity; source: Source; source_id: str; field: str | None; message: str
class RawRecord(BaseModel): source: Source; source_id: str; index: int; data: dict[str, Any]; id_problem: Literal["missing","duplicate"] | None = None
class NormalizedEvent(BaseModel):
    source; source_id; raw: dict[str, Any]   # deepcopy of input
    title: str | None; date: dt.date | None
    start: dt.datetime | None; end: dt.datetime | None   # aware, business tz
    time_known: bool                                     # == start is not None
    owner: str | None; owner_key: str | None             # CRM relationship_owner / Cal organizer email
    client_name: str | None; client_key: str | None; company: str | None   # CRM only
    attendees: list[str]        # Cal display list (repaired emails + invalid labels, source order); CRM []
    people: list[str]           # sorted unique person keys of identifiable participants
    external_people: list[str]  # sorted unique keys of non-internal participants
    external_domains: list[str] # sorted unique non-internal email domains (Cal); CRM []
    is_internal: bool | None
    location: str | None; meeting_link: str | None; mode: Mode
    meeting_type: str | None    # CRM raw; Cal None
    status: CanonicalStatus; status_detail: str | None ("completed" for CRM Completed); status_raw: str | None
    is_recurring: bool | None   # Cal only; CRM None
    created_at: dt.datetime | None   # aware, UTC
    notes: str | None           # CRM notes / Cal description
    issues: list[Issue] = []
```
model_dump(mode="json") must work.

### 1.5 app/ingest/adapters.py
class AdapterError(Exception); class SourceAdapter(Protocol): source: Source; def fetch(self) -> list[RawRecord]
class JsonFileAdapter(path: Path, source: Source, id_field: str).fetch(); crm_adapter(settings) (id_field crm_id); calendar_adapter(settings) (event_id).
Read encoding="utf-8". AdapterError (with path in message) for: missing file, invalid JSON, top-level not list, element not object. Missing/blank id → source_id = f"{source.upper()}-ROW-{index}", id_problem="missing". Repeated id: first keeps it, later → f"{id}~{index}", id_problem="duplicate". Output order = file order; never skip.

### 1.6 app/normalize/common.py (pure helpers)
- as_text(v) -> (str|None, wrong_type: bool): None→(None,False); str→stripped or None if empty; int/float→str(v); bool/list/dict→(None,True)
- parse_date(s) -> (date|None, fallback_fmt|None): %Y-%m-%d canonical (fmt None); then fixed order %m-%d/%Y, %m/%d/%Y; else (None,None). US month-first only, never DD/MM — document in docstring.
- parse_time(s) -> (time|None, canonical): canonical ^\d{2}:\d{2}$; also accept H:MM and HH:MM:SS with canonical False.
- parse_datetime(s, tz) -> ParsedDateTime NamedTuple (value, explicit_zone, canonical, date_only, date). datetime.fromisoformat; naive→replace(tzinfo=tz); aware→astimezone(tz), explicit_zone True. canonical regex ^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(Z|[+-]\d{2}:\d{2})?$. Date-only ^\d{4}-\d{2}-\d{2}$ → value None, date_only True, date set. Unparseable → all None/False.
- repair_email(s) -> (str, "ok"|"repaired"|"invalid"): lower+strip; replace \s*[\[(]\s*at\s*[\])]\s* → @ and \s*[\[(]\s*dot\s*[\])]\s* → .; validate ^[^@\s]+@[^@\s]+\.[^@\s]+$; "repaired" iff a bracket substitution happened and result valid; "invalid" returns original stripped string as label.
- email_domain(email) -> str; is_internal_domain(domain, internal_domains) -> bool (exact or subdomain)
- person_key_from_email(email) -> local part lowercased, strip +tag
- person_key_from_name(name) -> str|None: NFKD + drop combining marks, lowercase, delete apostrophes (' ’), other non-alnum → space, tokens joined by "."; empty → None. "Kevin O'Brien"→kevin.obrien; "Mary-Jane Smith"→mary.jane.smith
- is_placeholder(s): case-insens stripped membership in PLACEHOLDER_VALUES = {"multiple","various","tbd","tba","n/a","na","unknown","none","-","?"}
- infer_mode_from_location(loc) -> Mode: None/empty→unknown; URL (https?://) or word-boundary case-insens match of VIRTUAL_MARKERS=("zoom","teams","microsoft teams","google meet","webex","skype","virtual","online","dial-in") → virtual; other non-empty → in_person
- extract_url(text) -> first https?://\S+ or None
- map_status(raw) -> (CanonicalStatus, detail|None, recognized): case-insens scheduled/confirmed→confirmed; completed→confirmed+"completed"; tentative→tentative; cancelled/canceled→cancelled; else ("unknown",None,False). One mapping for both sources.
- map_meeting_type(raw) -> (Mode|None, is_internal, recognized): in-person/in person/inperson/onsite→in_person; virtual/remote/video→virtual; internal→(None,True,True) (mode from location); unknown→(None,False,False)
- class IssueCollector(source, source_id): add(code, severity, field, message); .issues
All constants module-level, documented, containing no record ids/people/companies.

### 1.7 Normalizers
normalize/crm.py normalize_crm(rec, settings); normalize/calendar.py normalize_calendar(rec, settings); normalize/__init__.py normalize(rec, settings) dispatch on rec.source, normalize_all(records, settings) preserves order.
HARD CONTRACT: never raise on any record content (missing keys, None, wrong JSON types). Use .get + as_text. Wrong type → VALUE_UNRECOGNIZED (warning) for that field, field treated as missing (no extra MISSING_FIELD).
CRM: title=subject; date via parse_date(meeting_date); time via parse_time(meeting_time); start=datetime.combine(date,time,tzinfo=tz) only if both known; end=None always (not an issue); owner=relationship_owner, owner_key=person_key_from_name; client_name/client_key/company from client_name/client_company — placeholder → None + PLACEHOLDER_VALUE; meeting_type raw; mode = mapped meeting_type mode or infer_mode_from_location(location) when None; is_internal from mapping; people={owner_key, client_key}−None; external_people={client_key} unless internal; meeting_link=extract_url(location); notes "" → None; created_at parsed → UTC (no TIMEZONE_EXPLICIT/FORMAT_INCONSISTENT for created_at).
Calendar: title; start/end via parse_datetime; date=start.date() in business tz or date-only date; organizer repair_email → owner = repaired organizer, owner_key = its key when valid; attendees: if str split on [,;]; each repair_email; display list = repaired email or invalid label; keys from valid emails only; people = organizer key + attendee keys; external_people/external_domains from valid emails with non-internal domain; is_internal = all valid emails (organizer+attendees) internal AND no invalid labels; location; meeting_link=extract_url(location); mode=infer_mode_from_location; notes=description; is_recurring bool or None (non-bool → VALUE_UNRECOGNIZED); client_name/client_key/company/meeting_type None.

### 1.8 Issue rules
| Code | Severity | When |
|---|---|---|
| DATE_REPAIRED | warning | meeting_date parsed with fallback fmt (message: raw, result, fmt) |
| DATE_UNPARSEABLE | error if record ends with no date (meeting_date/start_time); warning for meeting_time/end_time; info for created_at | value present but unparseable |
| TIMEZONE_EXPLICIT | info | start_time and/or end_time has Z/offset — ONE per record, field = comma-joined e.g. "start_time,end_time"; message shows original and converted local |
| FORMAT_INCONSISTENT | info (warning for date-only) | parsed but non-canonical: CRM meeting_time not HH:MM; Cal start/end non-canonical. One per field |
| EMAIL_REPAIRED | warning | one per repaired email (organizer or attendee) |
| EMAIL_INVALID | warning | one per unrepairable; kept as label |
| PLACEHOLDER_VALUE | warning | per field: client_name, client_company, relationship_owner, location |
| VALUE_UNRECOGNIZED | warning | status/meeting_type outside vocabulary, or wrong JSON type |
| ID_INVALID | error | rec.id_problem set |
| MISSING_FIELD | see below | None / "" / [] |
MISSING_FIELD severity — CRM: meeting_date error; meeting_time warning; subject warning; relationship_owner warning; client_name/client_company warning UNLESS meeting_type maps internal; location warning ONLY IF meeting_type maps in_person (else no issue); notes info; status warning; created_at info. Calendar: start_time error; end_time info; title warning; organizer warning; attendees warning; location info; description info; status warning; created_at info. Missing status → status="unknown".

### 1.9 Tests
conftest.py: settings=Settings.from_env({}); raw_crm/raw_cal from adapters over real files; events={source_id: NormalizedEvent} for all 42; helper events_for(settings) to re-normalize under another tz.
test_config.py: defaults == README §1 table; each env var overrides; INTERNAL_DOMAINS=" Firma.com, other.io ," → ("firma.com","other.io"); BUSINESS_TZ=Mars/Base → ValueError mentioning BUSINESS_TZ; bad MATCH_THRESHOLD raises; default paths exist.
test_adapters.py: real files → 20 CRM / 22 Cal, file order, ids from crm_id/event_id; tmp_path: missing file → AdapterError; top-level {} → AdapterError; non-object element → AdapterError; record without id → CRM-ROW-<i> + id_problem missing; repeated id → ~<i> suffix + id_problem duplicate, both returned; non-ASCII UTF-8 name loads.
test_normalize_common.py: parse_date("2025-03-15") canonical; "03-15/2025" → 2025-03-15 via %m-%d/%Y; "03/15/2025" fallback; "15/03/2025" and "garbage" → None. DST with real zone rules (no hardcoded offset): parse_datetime("2025-03-13T19:00:00Z", NY) → 15:00, offset −4h, explicit_zone True; "2025-03-07T19:00:00Z" → 14:00 (EST, pre-DST); "2025-03-14T20:00" → 20:00 NY, canonical False; "2025-03-14T20:00:00+00:00" explicit; "2025-03-14" date_only. Emails: raj.patel[at]atlasvc.com → repaired; "a (at) b (dot) com" → a@b.com; external-guests → invalid; normal → ok. Person keys: "Kevin O'Brien"→kevin.obrien; "José Núñez"→jose.nunez; "kevin.obrien+x@pinnaclegp.com"→kevin.obrien; ""→None. Placeholders: "Multiple", " tbd " True; "David Park" False. Mode: "Zoom - https://zoom.us/j/1", "Microsoft Teams", "Virtual - Microsoft Teams" → virtual; "Conference Room B" → in_person; None → unknown; "Meeting Room 2" → in_person. Status: Completed → (confirmed,"completed"); Canceled → cancelled; "postponed" → unknown, not recognized.
test_normalize_records.py (real data): 42 events, unique source_ids, raw == input dict. EXACT issue codes per record (sorted compare); every unlisted record must have []:
  CRM-1007: [MISSING_FIELD] field meeting_time
  CRM-1008: [DATE_REPAIRED]
  CRM-1010: [MISSING_FIELD] field notes, severity info
  CRM-1017: [PLACEHOLDER_VALUE] field client_name
  CAL-A4:   [TIMEZONE_EXPLICIT]
  CAL-A11:  [FORMAT_INCONSISTENT, MISSING_FIELD x3]  fields {end_time} / {attendees, location, description}
  CAL-A15:  [MISSING_FIELD] field location, severity info
  CAL-A16:  [EMAIL_REPAIRED]
  CAL-A20:  [EMAIL_INVALID]
Value spot checks: CAL-A4 start 2025-03-13 15:00 America/New_York, end 16:30; CRM-1004 start 14:00 NY; CRM-1008 date 2025-03-15; CRM-1007 date 2025-03-18, start None, time_known False; CAL-A16 raj.patel@atlasvc.com in attendees, raj.patel in people; CAL-A20 "external-guests" in attendees not people; CRM-1017 client_key None, company "Fund VII Investors"; CRM-1005 client_key kevin.obrien; CAL-A6 external_people ["kevin.obrien","sandra.mills"], external_domains ["pinnaclegp.com"]; CRM-1002 in_person; CAL-A2 virtual, meeting_link https://zoom.us/j/98765432100; CAL-A1 in_person; CAL-A15 unknown; CRM-1006 in_person + is_internal True; CRM-1003 virtual; CRM-1001 confirmed/status_detail completed; CRM-1009 cancelled; CAL-A11 tentative; CAL-A3 is_recurring True; all CRM is_recurring None; CRM-1006/1009/1013/1019 no MISSING_FIELD (Internal); CRM-1003/1014/1018 no location issue (Virtual).
TZ parameterization: BUSINESS_TZ=UTC → CAL-A4 start 19:00, CRM-1004 14:00 UTC; America/Los_Angeles → CAL-A4 12:00.
Determinism: normalizing twice → identical model_dump(mode="json").
Fuzz: for every key of a CRM and a Calendar sample record × mutations {deleted, None, "", 123, [], {}, True, "garbage"}: normalize() returns NormalizedEvent with same source_id, no raise; wrong types produce VALUE_UNRECOGNIZED.

### 1.10 Commands (Git Bash, from repo root)
```bash
cd backend
py -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest -q
grep -rEn "CRM-[0-9]|CAL-A[0-9]" app          # must print nothing
grep -rEni "meridian|pinnacle|crestview|summit|atlas|kevin|david|sarah|james\.wu" app   # must print nothing
.venv/Scripts/python -c "from app.config import get_settings as g; from app.ingest.adapters import crm_adapter as c, calendar_adapter as k; from app.normalize import normalize_all as n; s=g(); a=n(c(s).fetch(),s); b=n(k(s).fetch(),s); print(len(a),len(b), sum(len(e.issues) for e in a+b))"
# expected: 20 22 12
```
firma.com may appear only in config.py (as the default).

### 1.11 PLAN §10 entries Implementer must add
- New issue codes VALUE_UNRECOGNIZED and ID_INVALID (wrong types / unknown vocab / missing or duplicate ids handled without dropping records).
- Adapters guarantee unique source ids.
- MISSING_FIELD severity table.
- Phase split: P2 → P2 (dedupe/match) + P3 (merge/pipeline); later phases renumbered.

## Tester checklist (Phase 1)
1. Fresh venv install `py -m pip install -e ".[dev]"` succeeds; tzdata installed.
2. pytest -q all green, no skips/xfails.
3. Both greps print nothing; firma.com only in config.py default.
4. Smoke prints `20 22 12`.
5. data/*.json byte-identical (sha256 below).
6. Per-record issue table in test_normalize_records.py matches §1.9 exactly, "all others empty" assertion present.
7. DST test covers both sides of 2025-03-09 (EDT 15:00 and EST 14:00); BUSINESS_TZ override test exists.
8. Fuzz covers every field of both sources × all 8 mutations.
9. Code review: no `date: date` clash; utf-8 reads; no 3.13-only syntax/APIs; no try/except silently swallowing a whole record in normalizers; constants documented.
10. PLAN §10 has the 4 entries from §1.11.
11. Report: test count, deviations with justification, any data observation contradicting DATA_FINDINGS.

Original data checksums (sha256):
590791a532cce81606fc069d8d857eaa1dff7e54e624fcdfe0e85eddfcb47a08  data/calendar_events.json
acacdd90d808d905f41585770dff2634cfcdb7ef6cb410ac3f12d01bf7e50cbb  data/crm_events.json
