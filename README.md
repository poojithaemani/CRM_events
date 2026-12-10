# Event Sync Service

This service reads meeting records from two systems, a **CRM** and a **Calendar**, decides which records describe the
same real-world meeting, and serves one unified meeting list through a REST API and a React UI. For every value it
shows **which source it came from**, and it flags **where the sources disagree** without hiding either side.

![Meeting list: each meeting is badged by source (Both, CRM, Calendar), with conflict, issue and match-confidence badges](docs/screenshots/01-list.png)
*The meeting list, grouped by day. Badges show the source, conflicts, data issues and match confidence.*

**Result on the provided data:** 42 records in (20 CRM, 22 calendar) become **24 meetings** (17 matched, 3 CRM-only,
4 calendar-only). There is 1 superseded duplicate, **5 high-severity and 1 low-severity conflicts**, and **13
data-quality issues**.

- **Backend:** Python 3.12, FastAPI, Pydantic v2. Reconciliation is pure functions, and the data is held in memory.
- **Frontend:** React 19, TypeScript (strict) and Vite. The API types are generated from the backend's OpenAPI schema.
- **Run:** a single command, `docker compose up --build`. One container serves the UI, the API and the API docs on
  port 8000.

---

## Contents

1. [Quick start (Docker)](#1-quick-start-docker)
2. [What you'll see](#2-what-youll-see)
3. [How it works](#3-how-it-works)
4. [Key decisions](#4-key-decisions)
5. [How each data problem is handled](#5-how-each-data-problem-is-handled)
6. [API](#6-api)
7. [Configuration](#7-configuration)
8. [Running without Docker](#8-running-without-docker)
9. [Testing](#9-testing)
10. [Project structure](#10-project-structure)
11. [Assumptions](#11-assumptions)
12. [Known limitations and next steps](#12-known-limitations-and-next-steps)
13. [Time spent](#13-time-spent)
14. [AI usage](#14-ai-usage)

---

## 1. Quick start (Docker)

**Prerequisites:** Docker Desktop. Nothing else is needed: Node and Python run inside the build, and the final image
(Python 3.12, non-root user) is about 240 MB.

```bash
docker compose up --build
```

| URL | What |
|---|---|
| http://localhost:8000 | The web UI |
| http://localhost:8000/docs | Interactive API docs (Swagger UI) |
| http://localhost:8000/api/meetings | The raw API |

Stop it with `Ctrl+C`, or with `docker compose down` if you started it with `-d`.

**Changing settings.** Settings pass through from your shell (see [§7](#7-configuration)). A variable that is unset
or empty means the built-in default. For example:

```bash
BUSINESS_TZ=America/Chicago docker compose up --build
```

Under that setting the CRM's 14:00 for CRM-1004 is read as Chicago time, which is exactly the calendar's `19:00Z`. That
meeting's time conflict disappears, and the high-severity count drops from 5 to 4.

**Editing the data without rebuilding.** `./data` is mounted into the container read-only, so you edit the files on
your machine and the container sees the change. Edit `data/*.json`, then press **Re-sync** in the UI (or
`curl -X POST http://localhost:8000/api/sync`). For example, change CRM-1002's `meeting_type` from `"In-Person"` to
`"Virtual"` and its `location` from `"NYC Office - 30th Floor"` to `"Zoom"`, then re-sync. Its in-person-vs-Zoom
conflict disappears (location becomes `compatible`: *one is more specific*), and the high-severity count drops from 5
to 4. Both fields change because `meeting_type` alone would leave a correct high location conflict: the CRM would
still name an office while the calendar says Zoom. Work on a copy of the repository if you want to keep the original
files.

**When a sync fails** (for example, a file is malformed):
- the service keeps serving the last good data, and the UI shows a red banner with the error and a **Retry sync**
  button;
- `POST /api/sync` returns 503;
- `/api/health` reports `"status": "degraded"` with the error;
- the container's healthcheck turns **unhealthy** until a sync succeeds again.

If the very first sync fails, the service still starts. The data endpoints return 503 and health explains why.

> Submitting as a zip? Exclude ignored files (`git archive` after committing, or delete `.venv`, `node_modules`,
> `frontend/dist`).

---

## 2. What you'll see

**Meeting detail.** Selecting a meeting opens one row per field with the columns *CRM | Calendar | Shown | From |
Status*. "From" is a CRM or Calendar badge saying where the shown value came from, and each status carries a
one-sentence reason. Below the table are:
- the conflicts;
- the data-quality issues;
- the match explanation, with each signal's weight, score and reason;
- any superseded duplicates;
- the raw source records.

![Detail of CRM-1002 / CAL-A2: the Mode row is a conflict (in person vs virtual) and the Location row says it follows from that conflict](docs/screenshots/02-conflict-mode.png)
*CRM-1002 / CAL-A2. The CRM says in person and the calendar has a Zoom link. Mode is a high conflict. Location is
marked as following from that conflict, so the one disagreement is counted once.*

![Detail of CRM-1005 / CAL-A6 with a superseded duplicate CAL-A5 and a start-time conflict](docs/screenshots/03-duplicate.png)
*CRM-1005 matched to CAL-A6. The older calendar entry CAL-A5 is kept as a superseded duplicate, with the evidence.*

![Conflict card for CRM-1004: CRM 2:00 PM EDT, calendar 3:00 PM EDT](docs/screenshots/04-time-conflict.png)
*CRM-1004. The calendar's `19:00Z` is 3:00 PM EDT (DST began 9 March), one hour after the CRM's 2:00 PM.*

![Sync report: counts, unmatched record ids, the duplicate group and issue counts by type](docs/screenshots/05-sync-report.png)
*The sync report: counts, unmatched records (click an id to find it), the duplicate group and issues by type. The
settings and assumptions in effect follow further down the panel.*

![Degraded mode: a red banner reports the sync error while the last good data stays on screen](docs/screenshots/06-degraded.png)
*A failed re-sync. The error is shown and the last good data stays available.*

### The five field statuses

| Status | Meaning | Example from the data |
|---|---|---|
| `agree` | Same value after normalization | CRM-1005 / CAL-A6 location: "Boston Office" in both |
| `compatible` | Different, but both can be true | CRM-1011 / CAL-A12 location "NYC Office" vs "NYC Office - 12th Floor" (*one is more specific*); CRM-1001 status "Completed" vs "confirmed" |
| `conflict` | Both can't be true | CRM-1002 / CAL-A2 mode: in person vs virtual |
| `missing` | A system that could hold the value doesn't | CRM-1007 start: *CRM time unknown; the dates agree* |
| `single_source` | Only one system can hold the value at all | attendees (*only the calendar records attendees*); in a single-source meeting, every field that the meeting's one record has a value for |

In a matched meeting, absence that is expected by design keeps the status `missing`, but its reason starts with
**"not applicable"**. For example, CRM-1018 / CAL-A21 location reads *not applicable: CRM records a virtual meeting
(no location)*. In a single-source meeting, an empty field reads *the CRM record has no value* (CRM-1003 location),
and a field only the other system records reads *not recorded (calendar-only meeting)*.

### Conflicts vs issues

| | Conflict | Data-quality issue |
|---|---|---|
| What | Two usable records disagree | One record is malformed, incomplete or repaired |
| Example | 1009 *Cancelled* vs A10 *confirmed* | CRM-1008 date `"03-15/2025"` repaired |
| Where | `conflicts[]` on the meeting; red badges and cards | `issues[]` on the meeting; amber badges and the issues table |
| Severity | `high` / `low` | `error` / `warning` / `info` |

---

## 3. How it works

```
crm_events.json ──► adapter ──┐
                              ├─► normalize ─► dedupe ─► match ─► merge ─► snapshot store ─► REST API ─► React UI
calendar_events.json ► adapter┘   (each record) (per source) (across sources) (per field)
```

A sync runs at startup and again on `POST /api/sync`. Each stage is a pure function with its own tests. Only
`run_pipeline` reads files, and the store swaps in each new result in one step.

### Normalize

Each record is converted into one common shape. A malformed value never aborts the sync: it is repaired where the fix
is unambiguous, and in every case recorded as an issue.

- **Times.** Timestamps with no zone are read in `BUSINESS_TZ`, and explicit `Z` or offset timestamps are converted
  to it. Dates are ISO, with fallback formats `MM-DD/YYYY` and `MM/DD/YYYY`, which are US month-first only. The CRM
  has no end time.
- **People** become `first.last` keys. `"Kevin O'Brien"` becomes `kevin.obrien`, and `kevin.obrien@pinnaclegp.com`
  becomes `kevin.obrien`. This is how a CRM client name is found among calendar attendees.
- **Mode** comes from the CRM `meeting_type`, or from location text: Zoom, Teams, Webex and URLs mean virtual.
- **Status** is mapped to one vocabulary. Scheduled, Confirmed and Completed all mean `confirmed`, so they never
  conflict with the calendar's `confirmed`.

| Issue code | Severity | Example |
|---|---|---|
| `DATE_REPAIRED` | warning | CRM-1008 `"03-15/2025"` read as 2025-03-15 |
| `DATE_UNPARSEABLE` | error (date/start), warning (time/end), info (created_at) | none in the data |
| `TIMEZONE_EXPLICIT` | info | CAL-A4 `19:00Z` converted to 15:00 EDT |
| `FORMAT_INCONSISTENT` | info; warning for a calendar date with no time | CAL-A11 end `"2025-03-14T20:00"` (no seconds) |
| `EMAIL_REPAIRED` | warning | CAL-A16 `raj.patel[at]atlasvc.com` |
| `EMAIL_INVALID` | warning | CAL-A20 `"external-guests"`, kept as a label |
| `PLACEHOLDER_VALUE` | warning | CRM-1017 client `"Multiple"` |
| `MISSING_FIELD` | fixed per field: error / warning / info | CRM-1007 `meeting_time` (warning) |
| `VALUE_UNRECOGNIZED` | warning | unknown status or meeting type, wrong JSON type |
| `ID_INVALID` | error | missing or repeated source id (a synthetic id is assigned) |
| `POSSIBLE_DUPLICATE` | warning | CAL-A5, superseded by CAL-A6 (raised by dedupe) |

Expected gaps are not issues. An internal meeting has no client, and a virtual meeting has no room.

### Dedupe (within one source)

Two records from the same source are possible duplicates when all of these hold:
- they are on the **same date**;
- their starts are **at most 60 minutes apart**;
- they share an **external participant**, or their titles are **at least 80% similar**.

The most recently created record becomes the primary. The others are kept as *superseded*, with the evidence, and are
shown in the UI. Requiring the same date is what keeps the two "Weekly Team Sync" occurrences (CAL-A3 and CAL-A18)
apart.

### Match (across sources)

There is no shared id. Every CRM/Calendar pair whose dates are at most `MATCH_DATE_WINDOW_DAYS` (1) apart is scored on
five signals, each between 0 and 1 and each with a one-line reason:

| Signal | Weight | Scoring |
|---|---|---|
| People | 0.35 | client among the attendees 1.0; client absent but the owner attends 0.25; no named client (internal, or a placeholder such as "Multiple") and the owner attends 0.5; otherwise 0 |
| Company | 0.15 | a distinctive company word starts an attendee's email domain (`meridian` → `meridiancap.com`) or appears in the calendar title 1.0; both internal 1.0; otherwise 0 |
| Title | 0.25 | overlap coefficient of the meaningful words. Words of 4+ letters match by prefix, and an uppercase acronym matches ordinary words with its initials (`QBR` ↔ Quarterly Business Review) |
| Time | 0.15 | 1.0 at the same start, falling linearly to 0 at 180 minutes apart |
| Location | 0.10 | one location contains the other 1.0; wording overlaps 0.7; otherwise same mode 0.6, different mode 0, unknown 0.3 |

If a time, title or company is missing on one side, that signal scores a neutral 0.5. Status plays no part, so a meeting
cancelled in one system still finds its counterpart. Pairs are then accepted **greedily, best first, one-to-one**,
down to the **0.55** threshold.

The margin on the provided data, from the matcher's candidate list:

| Pair | Score | Note |
|---|---|---|
| CRM-1013 / CAL-A14 | 0.6375 | lowest accepted. The titles share only "prep", because "LPAC" isn't expanded; people, company, time and location carry it |
| CRM-1009 / CAL-A10 | 0.7417 | internal meeting. The owner attends; cancelled vs confirmed doesn't affect matching |
| CRM-1002 / CAL-A2 | 0.775 | in person vs virtual scores location 0; still clearly the same meeting |
| CRM-1017 / CAL-A19 | 0.385 | highest **rejected** candidate. Same owner and "VII", but different title and 5 hours apart |

### Merge

The shown value follows one fixed rule per field (precedence), and both source values are always kept:

| Field | Shown from |
|---|---|
| Title, notes, owner | CRM, with the calendar text shown alongside. Different free-text wording is `compatible` |
| Client, company | CRM only (`single_source`) |
| Start | Calendar time, then CRM time, then a bare date from either |
| End, attendees, recurrence | Calendar only (`single_source`) |
| Mode, location, meeting link | Calendar first, CRM if missing |
| Status | **Cancelled in either source wins** (high conflict). Otherwise the CRM; other disagreements are a low conflict |

Conflict rules:
- **Start.** Times 15 minutes or more apart (`TIME_CONFLICT_TOLERANCE_MIN`) are a **high** conflict. Closer times are
  `compatible`. Different dates are a conflict even when a time is unknown.
- **Mode.** In person vs virtual is a **high** conflict.
- **Meeting link.** Different links are a **low** conflict.
- **Owner vs organizer** is never a conflict: they are different roles.

Location is graded in order, and the first step that applies wins:
1. The same words → `agree`. One contained in the other → `compatible` ("one is more specific").
2. The modes differ → it follows from the mode conflict (`related_fields`), with no second conflict.
3. Both location strings read as virtual → it follows from a link conflict if there is one, else a low conflict
   ("different virtual platform or link").
4. Different room or floor identifiers ("Room A" vs "Room B"; digits inside a URL don't count) → a **high**
   conflict.
5. A shared distinctive word (ignoring office, room, floor and similar) → a **low** conflict, as for "The Palm - DC"
   vs "The Palm Restaurant".
6. Otherwise → a **high** conflict ("different places").

Each disagreement is counted once. A conflict lists the other fields it explains in `related_fields`, and those fields
point back to it. Meeting ids hash the primary records' `"<source>:<id>"`, so they are stable across re-syncs while
the matching stays the same.

---

## 4. Key decisions

**4.1 Show conflicts instead of resolving them silently.** Every field has a shown value, so the list is usable. Where
the sources disagree, both values stay visible and the disagreement is flagged with a reason.
*Trade-off:* the detail view holds more information than a plain list would.

**4.2 Trust each source for what it is good at.** The CRM is where the business relationship lives: client, company,
owner, title and notes. The calendar is what people join from: times, place, link and attendees. A cancellation in
either source wins. These are general rules, never per-record fixes.
*Trade-off:* a fixed rule can be wrong for one meeting, but the other value is always on screen.

**4.3 Explainable scoring, not opaque matching.** Five weighted signals with readable reasons are easy to debug and
to defend, and need no training data.
*Trade-off:* the weights are hand-set on 42 records. The robustness tests ([§9](#9-testing)) guard against
over-fitting, and the margin table in §3 shows how close the edge cases are.

**4.4 No record-specific logic.** No application code mentions a record id, person or company from the data, and a
test enforces this. Shuffling the input gives the same result. Removing CAL-A6 makes CRM-1005 match CAL-A5 on its own.
*Trade-off:* a few real-world quirks (see [§12](#12-known-limitations-and-next-steps)) stay visible instead of being
patched.

**4.5 Data issues and conflicts are different things.** An issue is about one record; a conflict is two usable records
disagreeing. They are separate in the model, the API and the UI.
*Trade-off:* two lists to read instead of one.

**4.6 Repair only when it is unambiguous, and always say so.** `"03-15/2025"` can only mean 15 March 2025.
`"external-guests"` is not an email, so it is kept as a label rather than guessed at.
*Trade-off:* some values stay unusable rather than being guessed into something usable.

**4.7 Nothing is dropped.** Each of the 42 input records appears exactly once in the output: as part of a matched
meeting, as a single-source meeting, or as a superseded duplicate. The pipeline raises an error if this ever fails to
hold.
*Trade-off:* junk records are shown too, with their issues.

**4.8 In-memory snapshot store, with degraded mode.** Forty-two records don't need a database. Each sync builds a new
immutable snapshot and swaps it in atomically. A failed sync keeps the previous one and reports the failure.
*Trade-off:* nothing survives a restart, and manual decisions can't be saved (see §12).

**4.9 Python backend, TypeScript frontend.** Python suits the data-heavy reconciliation, and FastAPI provides validated
models and OpenAPI.
*Trade-off:* two languages instead of one (the brief suggested TypeScript throughout).

**4.10 Types generated from a committed OpenAPI snapshot.** `frontend/openapi.json` is exported from the backend and
turned into TypeScript types. A backend test fails if the snapshot is stale, so the two sides can't drift, and the
frontend builds without a running backend.
*Trade-off:* changing the API means re-exporting the schema (one command, [§8](#8-running-without-docker)).

**4.11 One container serving the SPA and the API.** FastAPI serves the built React app. Deep links such as
`/?meeting=<id>` load the app, and unknown `/api/*` paths are always JSON 404s. One origin means no CORS.
*Trade-off:* the UI and API can't be scaled or deployed separately.

**4.12 A minimal frontend.** There is no router, data-fetching library or UI kit. View state (filters, selected
meeting, report) lives in the URL query string, filtering happens on the server, and times are shown in the business
time zone.
*Trade-off:* features such as caching or optimistic updates would need writing by hand.

---

## 5. How each data problem is handled

[docs/DATA_FINDINGS.md](docs/DATA_FINDINGS.md) has the record-by-record audit and the expected result that the
golden test enforces.

| Problem in the brief | Where | Handling and result |
|---|---|---|
| No common id | All records | Weighted, explained matching gives 17 pairs. The lowest is 0.6375 (1013/A14) and the best rejected is 0.385 |
| Meetings in one source only | CRM-1003, 1010, 1020; CAL-A3, A11, A18, A19 | Kept as `crm_only` / `calendar_only` meetings with a "Matching" explanation |
| Timestamps don't match | 1004/A4 (14:00 vs `19:00Z` = 15:00 EDT), 1005/A6 (11:00 vs 11:30), 1016/A17 (13:00 vs 15:00) | Matched on the other signals; three high time conflicts (60, 30 and 120 min) |
| Fields conflict | 1002/A2 in person vs Zoom; 1009/A10 Cancelled vs confirmed; 1017/A20 "The Palm - DC" vs "The Palm Restaurant" | Two high conflicts (mode, status; cancelled is shown) and one low conflict (location) |
| Duplicate within a source | CAL-A5 / CAL-A6 (same day, 30 min apart, same client) | A6 is primary and A5 is superseded (`POSSIBLE_DUPLICATE`). Weekly CAL-A3 / A18 are **not** merged |
| Missing / malformed fields | 1008 date, 1007 null time, A16 `[at]` email, A20 `external-guests`, 1017 `Multiple`, A11 empty fields, A4 explicit UTC | 13 issues, each repaired or kept as-is and always listed |

This is one defensible reconciliation. Where another reasonable policy would differ (for example, treating A5 and A6
as two meetings), the findings document says so.

---

## 6. API

Interactive documentation is at **`/docs`**, and the schema is at `/openapi.json`. The `operationId`s name the
generated frontend client functions.

| Method | Path | operationId | Returns |
|---|---|---|---|
| `GET` | `/api/health` | `health` | `status` (`ok` / `degraded`), `meetings`, `last_sync_at`, `last_error` |
| `GET` | `/api/meetings` | `listMeetings` | `{items: MeetingSummary[], total}`, sorted by date and time |
| `GET` | `/api/meetings/{meeting_id}` | `getMeeting` | the full `UnifiedMeeting`: fields, conflicts, issues, match explanation, duplicates, raw records |
| `GET` | `/api/sync-report` | `getSyncReport` | counts, unmatched ids, duplicate groups, issue counts, settings, assumptions |
| `POST` | `/api/sync` | `runSync` | re-reads both files, reconciles, and returns the new sync report |

**List filters** (all optional, combined with AND):

| Parameter | Meaning |
|---|---|
| `source` | `crm` (CRM-only), `calendar` (calendar-only), `both` (matched) |
| `has_conflicts`, `has_issues` | `true` / `false` |
| `severity` | `high` / `low`: at least one conflict of this severity |
| `issue_code` | at least one issue with this code, e.g. `EMAIL_REPAIRED` |
| `status` | the shown status: `confirmed`, `tentative`, `cancelled`, `unknown` |
| `date_from`, `date_to` | inclusive `YYYY-MM-DD`. Meetings without a date are excluded once a bound is set |
| `q` | case-insensitive search over both sources' title, notes, client, company, owner, location and attendees, plus meeting, record and duplicate ids |

**Errors.** 404 (unknown meeting) and 503 (no successful sync yet, or a failed re-sync) return
`{"detail": "<message>"}`. Invalid parameters return FastAPI's 422 shape, a list of
`{"type", "loc", "msg", "input"}`. A reversed date range is a 422 on `["query", "date_to"]`. Error messages name data
files by basename only.

<details>
<summary>Example: one field and one conflict (CRM-1002 / CAL-A2, from the running API)</summary>

```json
"mode": {
  "value": "virtual",
  "source": "calendar",
  "values": { "crm": "in_person", "calendar": "virtual" },
  "status": "conflict",
  "reason": "in person vs virtual"
}
```

```json
{
  "field": "mode",
  "related_fields": ["location"],
  "severity": "high",
  "crm": "in person (NYC Office - 30th Floor)",
  "calendar": "virtual (Zoom - https://zoom.us/j/98765432100)",
  "shown": "virtual",
  "newer_source": "crm",
  "message": "CRM says in person (NYC Office - 30th Floor), calendar says virtual (Zoom - https://zoom.us/j/98765432100); showing the calendar"
}
```

`newer_source` names the record created more recently. It is a hint only, because `created_at` is not a
last-modified time.
</details>

---

## 7. Configuration

Every setting has a default, and an environment variable overrides it. An empty or whitespace-only value counts as
unset. An invalid value (an unknown time zone, a threshold outside 0 to 1, a negative number) stops the service at
startup with a message naming the variable.

| Variable | Default | Meaning |
|---|---|---|
| `BUSINESS_TZ` | `America/New_York` | IANA zone for timestamps without one, and for display |
| `MATCH_THRESHOLD` | `0.55` | Minimum score (0 to 1) to link a CRM and a calendar record |
| `MATCH_DATE_WINDOW_DAYS` | `1` | Only records at most this many days apart are compared |
| `TIME_CONFLICT_TOLERANCE_MIN` | `15` | Start times this many minutes apart or more are a conflict |
| `INTERNAL_DOMAINS` | `firma.com` | Comma-separated staff email domains (subdomains included) |
| `CRM_DATA_PATH` | `<repo>/data/crm_events.json` | CRM input file |
| `CALENDAR_DATA_PATH` | `<repo>/data/calendar_events.json` | Calendar input file |
| `FRONTEND_DIST` | `<repo>/frontend/dist` if it exists | Built UI to serve at `/`. Without one, `/` redirects to `/docs` |

The Docker image sets `CRM_DATA_PATH`, `CALENDAR_DATA_PATH` and `FRONTEND_DIST` to its own paths. Compose passes the
first five variables through from your shell.

---

## 8. Running without Docker

Requires Python 3.12+ and Node.js 20.19+ or 22.12+ (Vite's requirement). The commands were verified in **Git Bash on
Windows**.

```bash
# Terminal 1: backend on http://localhost:8000
cd backend
py -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m uvicorn app.main:app --reload

# Terminal 2: frontend on http://localhost:5173
cd frontend
npm install
npm run dev
```

On macOS/Linux the equivalent (not verified here) is `python3 -m venv .venv`, then `.venv/bin/python` in place of
`.venv/Scripts/python`.

- **Dev proxy.** The Vite dev server proxies `/api`, `/docs` and `/openapi.json` to `http://localhost:8000`, so the
  browser talks to one origin and the API needs no CORS. To proxy elsewhere, set `API_PROXY_TARGET`, e.g.
  `API_PROXY_TARGET=http://localhost:9000 npm run dev`.
- **Serving a local build through uvicorn.** Run `npm run build` in `frontend/`. Uvicorn then serves the UI at
  http://localhost:8000 as well, because `FRONTEND_DIST` defaults to `frontend/dist` when it exists. Restart uvicorn
  after the first build (`--reload` does not watch `frontend/dist`; rebuild to see UI changes).
- **Regenerating the API types** after changing the backend's models or routes:

  ```bash
  cd backend && .venv/Scripts/python scripts/export_openapi.py   # writes frontend/openapi.json
  cd ../frontend && npm run gen:api                               # writes src/api/schema.ts
  ```

  `npm run build` runs `gen:api` first. `backend/tests/test_openapi_snapshot.py` fails if `frontend/openapi.json`
  is out of date.

---

## 9. Testing

```bash
# Backend: 1,100+ tests and the linter (from backend/)
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m ruff check .

# Frontend (from frontend/)
npm run typecheck
npm test
npm run build
```

The backend was also run on **Python 3.12** in a throwaway container. The repository is mounted read-only and
copied inside, so nothing is written back. From the repository root, in Git Bash:

```bash
MSYS_NO_PATHCONV=1 docker run --rm -v "$(pwd -W):/src:ro" python:3.12-slim sh -c \
 "cd /src && tar --exclude=.venv --exclude=__pycache__ --exclude='*.egg-info' -cf - backend data frontend/openapi.json | tar -C /tmp -xf - && cd /tmp/backend && pip install -q -e '.[dev]' && python -m pytest -q && python -m ruff check ."
```

On macOS/Linux use `$(pwd)` in place of `$(pwd -W)` and drop `MSYS_NO_PATHCONV=1`.

| Test file | What it proves |
|---|---|
| `test_golden.py` | The full pipeline on the provided data gives exactly the reconciliation in [DATA_FINDINGS §3](docs/DATA_FINDINGS.md#3-expected-reconciliation-golden-test): meetings, conflicts, issues, shown values and wording |
| `test_robustness.py` | Shuffled input gives the same result; removing CAL-A6 makes CRM-1005 match CAL-A5; changing `BUSINESS_TZ` moves only the zoned conflict; replacing record ids with opaque ones changes nothing; fuzzed records are reconciled without loss |
| `test_no_hardcoding.py` | No application code mentions record ids, people or companies from the data; `firma.com` appears only as the config default |
| `test_normalize_*.py`, `test_adapters.py` | Every parsing rule and issue code, the DST conversion, malformed files, and fuzzed values that never raise |
| `test_dedupe.py`, `test_matcher.py`, `test_similarity.py` | The duplicate rule, every signal tier, acronyms and prefixes, the hand-computed scores of all 17 pairs |
| `test_merge.py` | Field precedence, status mapping, the cancelled-wins rule, location grading, counting each disagreement once |
| `test_config.py` | Every environment variable's default and override, blank values meaning the default, invalid values rejected with the variable named |
| `test_api.py`, `test_store.py` | Every filter, 404/422/503 shapes, re-sync, last-good-data on failure, startup without data, no server paths in errors |
| `test_frontend_mount.py` | SPA deep links, assets, `/api/*` JSON 404, `/docs`, and path traversal attempts |
| `test_openapi_snapshot.py` | `frontend/openapi.json` matches the live schema |
| `frontend/src/test/*` | Formatting (time zones, DST), the API client, the field table, conflict cards, and the app flow with a mocked API |

---

## 10. Project structure

```
.
├── Dockerfile                  # two stages: build the UI with Node, run with python:3.12-slim
├── docker-compose.yml          # one service on :8000; ./data mounted read-only
├── backend/
│   ├── pyproject.toml          # dependencies, pytest and ruff config
│   ├── app/
│   │   ├── main.py             # create_app(); serves the API, /docs and the built UI
│   │   ├── config.py           # Settings from environment variables
│   │   ├── models.py           # Pydantic models: normalized, unified, conflict, issue, report
│   │   ├── store.py            # snapshot store with last-good-data fallback
│   │   ├── ingest/adapters.py  # JSON file adapters behind one interface
│   │   ├── normalize/          # common.py (parsing helpers), crm.py, calendar.py
│   │   ├── reconcile/          # common.py, dedupe.py, matcher.py, merge.py, pipeline.py
│   │   └── api/                # routes.py, filters.py, schemas.py
│   ├── scripts/export_openapi.py
│   └── tests/
├── frontend/
│   ├── openapi.json            # committed API schema snapshot (types are generated from it)
│   ├── vite.config.ts          # dev proxy, vitest config
│   └── src/
│       ├── App.tsx, main.tsx, styles.css
│       ├── api/                # schema.ts (generated), types.ts, client.ts
│       ├── components/         # list, detail, field table, conflicts, issues, sync report, ...
│       ├── hooks/useApi.ts
│       ├── lib/                # format.ts, labels.ts, urlState.ts
│       └── test/
├── data/                       # the provided input files (unchanged)
└── docs/
    ├── DATA_FINDINGS.md        # record-level audit and the expected reconciliation
    ├── PLAN.md                 # the plan written before coding, plus changes made during implementation
    ├── AI_COLLABORATION.md     # how AI was used
    ├── ai-specs/               # the phase specs the AI agents worked from
    └── screenshots/
```

---

## 11. Assumptions

1. **Timestamps without a zone are in `America/New_York`** (`BUSINESS_TZ`). Neither source states a zone, and the
   offices named (NYC, DC, Boston) are all Eastern.
2. **The calendar is better for logistics and the CRM for business context.** People join meetings from their
   calendar; the CRM is where the relationship is managed.
3. **`created_at` is a creation time, not a last-modified time.** It picks the primary record of a duplicate group and
   is shown as a hint on conflicts, but it never decides a conflict.
4. **`firma.com` is the firm's own domain.** Its attendees are staff, not clients (`INTERNAL_DOMAINS`).
5. **Free-text notes are not interpreted.** CRM-1009 says "rescheduled to 3/26", but no such meeting exists in either
   source, so none is created.
6. **Each recurring event record is one occurrence.** Recurrences are not expanded.
7. **Ambiguous dates are US month-first.** `03/04/2025` is March 4, never April 3.
8. **DST edge cases use the earlier offset** (`fold=0`). A wall time that doesn't exist, or occurs twice, takes the
   offset in effect before the change.

---

## 12. Known limitations and next steps

**Known limitations** (accepted, and visible rather than patched):

- **Acronym matching is literal.** It ignores meaning, so an unrelated phrase with the right initials can match
  ("LP Call" / "Lunch Plans"). Nested acronyms such as "LPAC" (LP Advisory Committee) are not modelled either, which
  is why 1013/A14 matches with a lower confidence (0.6375).
- **Room identifiers are compared strictly.** "30th Floor" and "Floor 30" count as different.
- **An unrecognised status** such as "Postponed" is treated as absent, and the other source's status is shown.
- **CRM-1009's note "rescheduled to 3/26"** is shown verbatim and not interpreted.
- **Assignment is greedy**, not globally optimal. It gives the same answer on this data and is easier to explain.
- **No authentication, persistence or manual overrides.** Recurrences are not expanded, and there is a single business
  time zone.

**Next steps**, in rough priority order:

1. **Manual overrides:** confirm, reject or link a match by hand, and keep that decision across re-syncs.
2. **Persistence:** SQLite or Postgres for meetings, overrides and a history of sync runs.
3. **Incremental sync from real APIs:** webhooks or polling, `updated_at` where available, and a diff between runs.
4. **Recurrence expansion:** expand RRULEs into occurrences and match each one.
5. **Better matching at scale:** optimal assignment (Hungarian algorithm), and weights tuned on labelled data.
6. **Per-user time zones** instead of one business time zone.

---

## 13. Time spent

| Phase | Time |
|---|---|
| Data audit and planning | 0.5 hr |
| Backend (normalize, reconcile, API) | 1 hr |
| Frontend | 0.5 hr |
| Docker | 0.25 hr |
| Tests and debugging | 0.5 hr |
| Docs and review | 0.5 hr |
| **Total** | **3.25 hours** |

Filled in by the author; reviewers calibrate to this.

---

## 14. AI usage

I used **Claude Code** throughout, and a second AI assistant as an independent reviewer of the plan. The design
decisions in the planning sessions were mine. The implementation plan and every phase were reviewed by the agents and
by me before moving forward. Implementation ran as a structured multi-agent workflow in which every claim had to be
backed by a test or a re-run:

- **Planner, Implementer, Tester.** One coordinating Claude Code session relayed messages between three agents. The
  Planner wrote each phase's spec, the Implementer built it, and the Tester re-ran everything independently.
- **Expected values were computed by hand before the code existed.** For example, all 17 match scores were predicted
  to 4 decimal places, and the first implementation reproduced them.
- **The Tester checked each phase:** fresh environments, adversarial checks (corrupted data files on a copy, a stale
  schema snapshot, a clean-copy Docker build) and headless-browser screenshots.
- **The Planner then reviewed each phase:** approved with fix-ups, or sent it back.
- **I reviewed each phase before advancing:** I checked the result against the requirements and supplied data,
  accepted justified changes, and rejected or adjusted suggestions that did not fit.
- **Two rules held throughout.** No record-specific logic, enforced by a test. Expected values were never tuned to
  make the code pass: disagreements were analysed instead.
- **Findings from review changed the design.** Examples are the UTC-based time arithmetic across DST and counting
  each disagreement once.

The full log is in [docs/AI_COLLABORATION.md](docs/AI_COLLABORATION.md). The original plan and its changes are in
[docs/PLAN.md](docs/PLAN.md), and the phase specs the agents worked from are in [docs/ai-specs/](docs/ai-specs/).
