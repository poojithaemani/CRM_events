# PHASE 5 SPEC (from Planner) — P4 fix-ups + React/TS/Vite frontend

Phase 4 APPROVED (deviations 1, 2, 5, 6 accepted; structural parts of 3 and 4 accepted). Do section A first (all backend, before any frontend text depends on it).

## A. Phase 4 fix-ups
| ID | Decision | Test |
|---|---|---|
| B1 | Single-source meetings: field WITH a value → reason "only in the CRM (CRM-only meeting)" / "only in the calendar (calendar-only meeting)"; field WITHOUT a value → "not recorded (… meeting)". Field-specific one-system wording (attendees, client, …) still wins. Update pinned tests test_golden.py:184, test_merge.py:286/290 | CRM-1010 detail: title reason "only in the CRM (CRM-only meeting)"; CAL-A3: a field the calendar has no value for says "not recorded (calendar-only meeting)"; NO field with a value has a reason starting "not recorded" |
| B2 | POST /api/sync 503 appends "The previous data is still being served." only when a snapshot exists; otherwise "No data is available yet." | both variants tested |
| B3 | Client-facing messages (503 detail, Health.last_error) contain only the file BASENAME; full paths only in server log. SyncReport.settings shows basenames of data paths too | error text contains crm_events.json and not ":\" nor "/Users" nor "/home" |
| 422 shape | date_from > date_to raises RequestValidationError([{"type":"value_error","loc":["query","date_to"],"msg":"date_to must be on or after date_from","input":...}]) so all 422s share the declared HTTPValidationError schema | 422 detail is a list; detail[0].loc == ["query","date_to"] |
| (a) | Add SourceValues(BaseModel) {crm: FieldScalar, calendar: FieldScalar}; FieldValue.values: SourceValues. JSON shape unchanged (golden untouched) | OpenAPI FieldValue.values is a $ref to SourceValues |
| (b) | handled in UI (B.5) | — |
| (c) | Add ErrorDetail(BaseModel){detail: str}; responses={404: {"model": ErrorDetail}, 503: {"model": ErrorDetail}} on getMeeting; 503 on listMeetings, getSyncReport, runSync | response codes present in OpenAPI |
| (d) | accept raw/settings as Record<string, unknown> | — |
| (e) | handled in UI (B.5) | — |
| (f) | Field(description=...) on non-obvious properties of UnifiedMeeting, Conflict, SyncCounts, Issue | — |
| Warning | silence the starlette/httpx TestClient deprecation via a targeted filterwarnings entry in pyproject.toml | pytest -q shows no warnings |
NEW — OpenAPI snapshot (frontend builds without a running server): backend/scripts/export_openapi.py writes create_app(sync_on_startup=False).openapi() to frontend/openapi.json (indent=2, sort_keys=True, trailing newline). backend/tests/test_openapi_snapshot.py asserts the file equals the live schema; failure message says to run `py scripts/export_openapi.py`.

## B. PHASE 5: React + TypeScript + Vite frontend
Goal: user sees every reconciled meeting, which source each value came from, and where/why sources disagree. Polish not graded; clarity is. Minimal deps: no UI kit, no router, no data-fetching lib, no ESLint (strict tsc is the lint).

### B.1 Scaffold (write files by hand — don't use interactive `npm create vite`)
```
frontend/
  package.json  package-lock.json  tsconfig.json  vite.config.ts  index.html  openapi.json (exported)
  src/
    main.tsx  App.tsx  styles.css
    api/schema.ts (GENERATED, do not edit)  api/types.ts  api/client.ts
    lib/format.ts  lib/labels.ts  lib/urlState.ts
    hooks/useApi.ts
    components/HealthBanner.tsx Toolbar.tsx FilterBar.tsx MeetingList.tsx MeetingRow.tsx Badges.tsx
               MeetingDetail.tsx FieldTable.tsx ConflictList.tsx IssueList.tsx MatchExplanation.tsx
               DuplicateList.tsx RawRecords.tsx SyncReportPanel.tsx StatusMessage.tsx
    test/fixtures.ts test/format.test.ts test/client.test.ts test/FieldTable.test.tsx test/App.test.tsx
```
Deps (npm install for current stable; commit package-lock.json): runtime react, react-dom (19.x). Dev: typescript (5.x), vite (latest stable), @vitejs/plugin-react, @types/react, @types/react-dom, openapi-typescript (7.x), vitest, jsdom, @testing-library/react, @testing-library/dom.
package.json scripts:
```json
"dev": "vite",
"gen:api": "openapi-typescript openapi.json -o src/api/schema.ts",
"prebuild": "npm run gen:api",
"build": "tsc --noEmit && vite build",
"typecheck": "tsc --noEmit",
"test": "vitest run",
"preview": "vite preview"
```
tsconfig.json (single): strict, noUnusedLocals, noUnusedParameters, noFallthroughCasesInSwitch, noUncheckedIndexedAccess, jsx "react-jsx", moduleResolution "bundler", module/target "ES2022", lib ["ES2022","DOM","DOM.Iterable"], skipLibCheck, noEmit, include ["src","vite.config.ts"].
vite.config.ts: react plugin; server.proxy for /api, /docs, /openapi.json → process.env.API_PROXY_TARGET ?? "http://localhost:8000"; build.outDir "dist"; test: { environment: "jsdom" } (via `/// <reference types="vitest/config" />`).
Type flow: frontend/openapi.json (backend script, pytest-guarded) → npm run gen:api → schema.ts (both committed; prebuild regenerates so build never uses stale types).

### B.2 api/types.ts, api/client.ts
types.ts: readable aliases of generated types — UnifiedMeeting, MeetingSummary, MeetingList, FieldValue, FieldStatus, Conflict, Issue, SyncReport, Health, Source, MeetingFields, ListParams (= operations["listMeetings"]["parameters"]["query"]). NO hand-written duplicates of backend types.
client.ts: class ApiError extends Error { status: number; detail: string } — parse body: string detail → as is; list detail (422) → msgs joined with "; "; else HTTP status text. buildQuery(params: ListParams): omits undefined, "" and false for has_* flags (only true sent). Functions (optional AbortSignal, relative /api/... URLs): getHealth(), listMeetings(params), getMeeting(id) (encodeURIComponent), getSyncReport(), runSync() (POST).

### B.3 State and URL
No global store. App owns filters, selectedId, showReport, refreshToken (bumped after sync to refetch). hooks/useApi.ts: useApi<T>(fn: (signal) => Promise<T>, deps) → {data, error, loading, reload}; AbortController; ignores aborted results (slow old response never overwrites newer). lib/urlState.ts: filters + meeting=<id> in query string (shareable/reloadable); filter changes history.replaceState; selecting a meeting pushState; popstate restores. Search box debounced 250 ms.

### B.4 Layout and views
Top bar: title "Event Sync Service"; "Times shown in <business_tz>" (from report.settings.business_tz); "Sync report" toggle; "Re-sync" button (disabled + "Syncing…" while running; on success aria-live="polite" message "Synced at HH:MM — N meetings"; on failure the error detail). After sync bump refreshToken → refetch list, report, health, open detail; if the open meeting now 404s, detail shows "This meeting no longer exists after the re-sync."
HealthBanner: fetch /api/health on load and after each sync; status degraded → prominent role="alert" banner "Data sync problem: <last_error>" + "Showing the last good data" when meetings > 0 + "Retry sync" button. If list returns 503 show the same banner text in the list area.
FilterBar (server-side via API params): Source select All / Both (matched) / CRM only / Calendar only; checkboxes "Conflicts only", "Issues only"; Status select All / Confirmed / Tentative / Cancelled; search input with <label>; "Clear filters"; result count "N meetings".
MeetingList (left pane): grouped by date with headings like "Mon 10 Mar 2025" (no-date last under "No date"; keep server order). Each MeetingRow is a <button> (aria-current="true" when selected) showing: time in business tz (or "time unknown"); title (strike-through + text label "Cancelled" when cancelled); client · company if present; source badge CRM / Calendar / Both; red conflict badge e.g. "2 conflicts (high)" if conflict_count>0; amber issue badge "3 issues" if issue_count>0; "+1 superseded" if duplicate_count>0; confidence % for matched. Empty: "No meetings match these filters" + Clear button. Loading "Loading meetings…". Errors via StatusMessage with Retry.
MeetingDetail (right pane when selectedId): Header: title, date/time, source badges with record ids (e.g. "CRM CRM-1004" · "Calendar CAL-A4"), match status. Summary chips "N conflicts", "N issues".
FieldTable: <table> columns Field | CRM | Calendar | Shown | From | Status. CRM/Calendar show values.crm / values.calendar; "From" = source badge or "—"; Status cell = coloured pill WITH text label (agree / compatible / conflict / missing / single source) and the reason in small muted text below (always visible, no hover). Conflict rows red left border + background. A row named in some conflict's related_fields gets the note "see <field> conflict". Row order/labels: Title, Start, End, Status, Mode, Location, Meeting link, Client, Company, Owner / organizer, Attendees, Notes, Recurring.
ConflictList: one card per conflict: severity badge (HIGH/LOW text), field (+ "also affects: location" if related), "CRM: …" / "Calendar: …", "Shown: …", message, "<CRM|Calendar> record was created more recently (hint only)" when newer_source. Empty: "No conflicts between sources."
IssueList: table Severity | Code | Source (badge + id) | Field | Message; separate section titled "Data quality issues" (not part of conflicts). Empty: "No data quality issues."
MatchExplanation (matched): confidence % vs threshold (report.settings.match_threshold); breakdown table Signal | Weight | Score | Reason (weights constant in labels.ts mirroring backend, with a comment pointing to app/reconcile/matcher.py — backend only exposes the breakdown values). Single-source: "Only in the <CRM|calendar>; no record in the other system scored above the match threshold."
DuplicateList: each superseded record: id, created_at, reason, raw JSON in <details>.
RawRecords: per source record <details><summary>CRM CRM-1004 (raw)</summary><pre>JSON.stringify(raw, null, 2)</pre></details>.
SyncReportPanel (toggle; replaces detail pane): counts grid (records per source, meetings, matched, CRM-only, calendar-only, superseded, conflicts high/low, issues); unmatched CRM / Calendar ids each a button that sets q=<id> (filters list to it); duplicate groups; issue counts by code table; settings key/value; assumptions list; generated_at.

### B.5 Formatting (lib/format.ts, pure, tested)
formatDateTime(iso, tz): if iso matches ^\d{4}-\d{2}-\d{2}$ → formatted date + " (time unknown)"; else Intl.DateTimeFormat("en-US", {timeZone: tz, dateStyle: "medium", timeStyle: "short", timeZoneName: "short"}) — e.g. 2025-03-13T15:00:00-04:00 → "Mar 13, 2025, 3:00 PM EDT". formatTime for list rows. formatFieldValue(field: keyof MeetingFields, v: FieldScalar, tz): string | string[] narrowing by field: start/end → formatDateTime; attendees → list; is_recurring → Yes/No; mode → "In person"/"Virtual"/"Unknown"; status → capitalized; null/empty → "—". Meeting links rendered as <a href rel="noopener noreferrer" target="_blank"> ONLY when matching ^https?:// else plain text. NEVER dangerouslySetInnerHTML. tz falls back to the browser zone until the report loads.

### B.6 Colours and accessibility
CSS variables in styles.css: sources CRM teal / Calendar indigo / Both slate; status agree green, compatible blue, conflict red, missing neutral grey, single_source light grey; severity high red, low orange; issues amber. EVERY coloured element also has a text label (never colour alone). Semantic <table> with <th scope="col"> and <th scope="row"> for field names. All controls real <button>/<select>/<input> with associated <label>. Visible :focus-visible outline. Landmarks <header>, <main>, <nav aria-label="Meetings"> for the list. Readable contrast (not formally audited).

### B.7 Tests (vitest, minimal)
format.test.ts: date-only start → "(time unknown)"; 2025-03-13T19:00:00Z in America/New_York contains "3:00 PM" and "EDT"; 2025-03-07T19:00:00Z → "2:00 PM" and "EST"; mode/status labels; a javascript: link is not treated as a URL.
client.test.ts: buildQuery omits empty values and false flags; ApiError parses string detail and list detail (422).
FieldTable.test.tsx: render a hand-built typed UnifiedMeeting fixture modelled on CRM-1002/CAL-A2; assert mode row shows "In person" and "Virtual" and the "conflict" text label; location row shows "see mode conflict"; reason text visible.
App.test.tsx: mock fetch (vi.fn routing on URL: health, sync-report, list with 2 summaries, one detail): list renders with CRM/Calendar/Both badges; clicking a row shows the detail with "Data quality issues" and the conflict card; list 503 → banner text appears.
test/fixtures.ts typed against schema.ts (schema changes break compilation).

### B.8 Commands (Git Bash)
```bash
cd backend && .venv/Scripts/python scripts/export_openapi.py && .venv/Scripts/python -m pytest -q
cd ../frontend && npm install && npm run gen:api && npm run typecheck && npm test && npm run build
# live: terminal 1
cd backend && .venv/Scripts/python -m uvicorn app.main:app --port 8000
# terminal 2
cd frontend && npm run dev            # http://localhost:5173
curl -s localhost:5173/api/health     # proxied -> {"status":"ok","meetings":24,...}
curl -s localhost:5173/ | grep -c 'id="root"'   # 1
```

### B.9 PLAN §10 / docs notes
Types generated from committed openapi.json snapshot guarded by a pytest test; no router / data-fetching lib / ESLint (minimal deps); server-side filtering; UI shows business-tz times; UI match weights mirror backend constant; Vite dev proxy means no CORS. README itself updated in P7 — Implementer lists README points in the report.

## C. Tester checklist (Phase 5)
1. P4 fix-ups: B1 wording (no "not recorded" on any field with a value across all 24 meetings, via the API); B2 both variants; B3 no absolute paths in client-facing text or settings; 422 list shape at loc ["query","date_to"]; SourceValues and ErrorDetail in OpenAPI; descriptions; no pytest warnings; snapshot test passes and fails when openapi.json is stale (try on a copy, restore).
2. Backend pytest -q green; golden structure unchanged.
3. Frontend clean on fresh install: npm install, typecheck no errors, npm test all pass, npm run build → dist/index.html + assets; schema.ts regenerates identically.
4. Deps exactly the B.1 list; no dangerouslySetInnerHTML (grep); no hand-written backend type duplicates (via types.ts aliases).
5. Live check through the proxy (B.8 curls). If a browser tool is available, walk through with screenshots; otherwise cover via App/FieldTable tests + component reading: list shows 24 meetings grouped by date with source/conflict/issue badges, CRM-1009 struck through + "Cancelled"; the 6 conflict meetings each show their conflict with CRM/Calendar values (1002 mode + "also affects location", 1004/1005/1016 start, 1009 status, 1017 location low) and newer-source hint; 1005/A6 shows CAL-A5 superseded with reason + raw JSON and the POSSIBLE_DUPLICATE issue; CAL-A11 shows 4 issues in the separate section; CRM-1007 start shows "time unknown" on CRM side and calendar time as shown; 1004 times read 2:00 PM EDT (CRM) and 3:00 PM EDT (Calendar); filters (source, conflicts only, issues only, status, search "pinnacle" → 2) and Clear work; URL updates and reload restores view; re-sync shows live message and keeps selection; sync report panel shows counts, unmatched ids (click filters list), duplicate group, assumptions; degraded mode: backend pointed at a corrupted COPY + restart → banner + Retry.
6. Accessibility basics: labelled inputs, rows are buttons, statuses have text labels, focus visible, aria-live sync message.
7. data/ unchanged (sha256); test_no_hardcoding passes.
8. Report: commands + results, screenshots or the method used instead, anything a reviewer might find confusing in the UI, list of README points for P7.
