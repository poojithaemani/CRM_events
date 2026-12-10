# Implementation Plan: Event Sync Service

> This is the working plan, written before implementation. It is kept as-is on purpose so reviewers can compare
> the plan with what was built. Changes made during implementation are recorded in
> [§10 Plan changes](#10-plan-changes-during-implementation).

## 1. Goal

Build a service that:

1. **Ingests** CRM and Calendar meeting records.
2. **Reconciles** records that describe the same real-world meeting.
3. **Serves** a unified meeting list through a REST API and a React UI. For every value, the UI shows **which source it came
   from** and **where the sources disagree**.

The hard part is reconciliation, not CRUD. The design has three aims: every decision can be explained, no record is
silently dropped, and every rule is general (nothing is keyed to a specific record ID).

## 2. Stack

| Layer | Choice | Why |
|---|---|---|
| Backend | **Python 3.12 + FastAPI + Pydantic v2** | Typed models, automatic OpenAPI docs, and fast to write data-heavy logic in. |
| Time zones | stdlib `zoneinfo` + `tzdata` package | Handles daylight saving correctly. `tzdata` is needed on Windows, which has no system IANA database. |
| String similarity | stdlib (`difflib`, token sets) | No extra dependency, and the results are easy to explain. |
| Frontend | **React + TypeScript + Vite** | Simple and fast. No UI library needed, since visual polish is not graded. |
| API types | `openapi-typescript`, generated from FastAPI's `/openapi.json` | Frontend types stay in step with the backend models. |
| Storage | In-memory, rebuilt on startup or `POST /api/sync` | 42 records don't need a database. Ingestion sits behind an adapter interface so a real database or API can replace it later. |
| Tests | `pytest` (+ FastAPI `TestClient`) | Reconciliation logic is where correctness matters. |
| Run | **`docker compose up --build`** → http://localhost:8000 | One command. A multi-stage image builds the React app, and FastAPI serves it alongside the API. |

## 3. Pipeline

```
 data/crm_events.json ──► CrmAdapter ──┐
                                       ├─► normalize ─► dedupe (per source) ─► match (cross-source) ─► merge ─► store ─► REST ─► React
 data/calendar_events.json ► CalAdapter┘      │               │                     │                   │
                                         issues[]       duplicate groups      score + reasons     fields + conflicts[]
```

Each stage is a pure function from input to output, so each can be unit-tested on its own.

### 3.1 Normalize

Every raw record is converted to a common `NormalizedEvent`:

| Field | Notes |
|---|---|
| `source`, `source_id`, `raw` | Provenance. The raw record is always kept. |
| `title` | CRM `subject` / Calendar `title` |
| `date`, `start`, `end`, `time_known` | Timezone-aware datetimes in the configured business zone |
| `people` | Normalized person keys (`"Kevin O'Brien"` → `kevin.obrien`, `kevin.obrien@pinnaclegp.com` → `kevin.obrien`) |
| `owner_key`, `client_key`, `company` | CRM business fields. For Calendar, the organizer and external attendees. |
| `location`, `mode` | `mode` ∈ `virtual / in_person / unknown`, worked out from the CRM `meeting_type` or from location text (Zoom, Teams, URL) |
| `status` | Mapped to one shared vocabulary (see 3.4) |
| `is_recurring`, `created_at`, `notes` | |
| `issues[]` | Data-quality findings for this record (see below) |

**Parsing rules (explicit, never guessing):**
- Dates: accept `YYYY-MM-DD`. Fallback formats are tried in a fixed, documented order (`MM-DD/YYYY`, `MM/DD/YYYY`).
  A repaired value raises `DATE_REPAIRED`. A value that can't be parsed raises `DATE_UNPARSEABLE`, and the record is kept
  but cannot be matched.
- Datetimes: ISO-8601 with or without seconds. If it has `Z` or an offset, convert it to the business zone and raise
  `TIMEZONE_EXPLICIT` (the only such record is inconsistent with the rest of the file). If it has no zone, interpret it in the
  business zone (default `America/New_York`, configurable). This assumption is documented, not hidden.
- Emails: obfuscated forms such as `[at]` are repaired (`EMAIL_REPAIRED`). Values that can't be repaired (e.g. `external-guests`)
  are kept as labels and raise `EMAIL_INVALID`.
- Placeholder values (`"Multiple"`) are treated as unknown and raise `PLACEHOLDER_VALUE`.
- Missing or empty values (`null`, `""`, `[]`) raise `MISSING_FIELD` only where the field matters (time, attendees, location
  for an in-person meeting).

### 3.2 Dedupe (within one source)

Records from the **same source** are grouped as possible duplicates when **all** of these hold:
- same date
- overlapping or nearly overlapping time windows (start times within 60 min)
- at least one shared **external** participant, or a title similarity at or above the threshold

The record with the latest `created_at` becomes the **primary**. The others are kept on the group as `superseded`,
shown in the UI, and flagged `POSSIBLE_DUPLICATE`. Nothing is deleted.

Requiring the same date stops recurring instances (e.g. two "Weekly Team Sync" entries a week apart) from being
merged.

### 3.3 Match (across sources)

1. **Blocking:** compare only CRM and Calendar primaries whose dates are within `MATCH_DATE_WINDOW_DAYS`
   (default ±1, configurable).
2. **Weighted score**, 0–1, with a per-signal breakdown stored for display:

   | Signal | Weight (initial, tuned with tests) | How |
   |---|---|---|
   | People overlap | 0.35 | CRM client/owner keys vs Calendar attendee/organizer keys |
   | Company | 0.15 | Words from the CRM company vs attendee email domains and title words |
   | Title similarity | 0.25 | Overlap of word sets after removing stop words |
   | Time proximity | 0.15 | 1.0 at 0 min, falling linearly to 0 at 180 min. Neutral 0.5 if a time is missing. |
   | Location | 0.10 | Same, one contains the other, or the same mode |

3. **One-to-one assignment:** greedy, highest score first, above `MATCH_THRESHOLD` (initially 0.55). Greedy is
   enough at this size, and the README says so.
4. Every match stores `confidence` and readable `reasons[]`, e.g.
   `"attendee david.park matches CRM client David Park"`.

Cancelled status does **not** lower the match score. A cancelled CRM record must still match its calendar entry, or
the status conflict would never appear.

### 3.4 Merge and conflict detection

Each field of a unified meeting looks like this:

```json
{ "value": "...", "source": "crm|calendar", "values": { "crm": "...", "calendar": "..." },
  "status": "agree|compatible|conflict|missing|single_source", "reason": "..." }
```

**Field precedence (general rules, not per record):**

| Field | Shown value | Reason |
|---|---|---|
| Client, company, owner, meeting type | CRM | The CRM records the business relationship. |
| Start / end time | Calendar, falling back to CRM | The calendar is what attendees actually join from. |
| Attendees, meeting link, recurrence | Calendar | Only the calendar has them. |
| Location | Calendar, falling back to CRM | More specific, and closer to the time of the meeting. |
| Status | **Cancelled in either source → Cancelled + conflict.** Any other disagreement → CRM value + conflict | It is safer to show a cancellation than to send someone to a cancelled meeting. |
| Title, notes/description | CRM shown, Calendar shown next to it | Free text. Wording differences are informational, **not** conflicts. |

**Status vocabulary mapping** (otherwise every CRM `Completed`/`Scheduled` would look like a conflict with Calendar `confirmed`):

| CRM | Calendar | Canonical |
|---|---|---|
| Scheduled, Confirmed, Completed | confirmed | `confirmed` (Completed keeps a `completed` sub-state) |
| Tentative | tentative | `tentative` |
| Cancelled | cancelled | `cancelled` |

**How differences are graded:**
- `agree`: the values are equal after normalization.
- `compatible`: one value refines the other (`Conference Room B` ⊂ `HQ - Conference Room B`; `Zoom` vs `Zoom - <link>`;
  CRM `Virtual` vs Calendar `Microsoft Teams`).
- `conflict`: the values are incompatible. Severity is **high** for a mode mismatch (in-person vs virtual), a time difference of
  at least `TIME_CONFLICT_TOLERANCE_MIN` (default 15), or a cancelled/active disagreement. Severity is **low** for different
  physical-location wording that partly overlaps (`The Palm - DC` vs `The Palm Restaurant`).
- `missing`: one source has no value. This is reported as an *issue*, not a conflict.

The detail view shows which source was **created more recently** (`created_at`) next to each conflict, as a hint.
`created_at` is not `updated_at`, so the hint never decides the conflict on its own.

**Keep conflicts and issues separate:**
- `conflicts[]`: the two sources disagree about the same meeting.
- `issues[]`: one record is malformed, repaired, incomplete, or a possible duplicate.

## 4. Data model (API)

```
UnifiedMeeting
  id                 stable: "mtg_" + sha1(sorted source ids)[:10]
  match_status       matched | crm_only | calendar_only
  confidence         float | null
  match_reasons      [str]
  score_breakdown    {people, company, title, time, location}
  fields             {title, start, end, client_name, client_company, owner, mode, location,
                      attendees, status, notes, is_recurring} → FieldValue
  conflicts          [{field, severity, crm, calendar, newer_source, message}]
  issues             [{code, severity, source, source_id, field, message}]
  sources            [{system, id, created_at, raw}]
  duplicates         [{system, id, reason, raw}]
SyncReport
  counts, unmatched ids, duplicate groups, issue counts by code, assumptions/config in effect, generated_at
```

## 5. REST API

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | Liveness |
| GET | `/api/meetings` | List. Filters: `source=crm\|calendar\|both`, `has_conflicts`, `has_issues`, `status`, `q` (text) |
| GET | `/api/meetings/{id}` | Full detail: fields, conflicts, issues, match explanation, raw records, duplicates |
| GET | `/api/sync-report` | Ingestion and reconciliation summary |
| POST | `/api/sync` | Re-run the pipeline from the sources and return the report |
| GET | `/docs` | Swagger UI (built into FastAPI) |

## 6. Frontend

- **Meeting list:** sorted by start, grouped by date. Badges show source (`CRM`, `Calendar`, `Both`), conflict count (red),
  issue count (amber), and status (cancelled shown struck through). Filters cover source, conflicts only, issues only, and search.
- **Meeting detail:** a field comparison table, **Field | CRM | Calendar | Shown value | Source | Status**, with colour per
  status. Below it: a conflicts list with the "newer source" hint, an issues list, the match explanation (score breakdown and
  reasons), duplicate/superseded records, and the raw source JSON (collapsible).
- **Sync report panel:** counts, unmatched records, duplicate groups, issues by type, and the assumptions in effect
  (time zone, thresholds).

## 7. Repository layout

```
backend/
  app/
    main.py                 FastAPI app, routes mounted, SPA static files served
    config.py               business tz, thresholds, internal domains, data paths (env-overridable)
    models.py               Pydantic: raw records, NormalizedEvent, UnifiedMeeting, SyncReport
    ingest/adapters.py      SourceAdapter protocol, JsonFileAdapter (CRM, Calendar)
    normalize/              common.py (dates, people, emails, locations, status), crm.py, calendar.py
    reconcile/              dedupe.py, matcher.py, merge.py, pipeline.py
    store.py                in-memory store
    api/routes.py
  tests/                    test_normalize, test_dedupe, test_matcher, test_merge, test_golden, test_api
  pyproject.toml
frontend/
  src/ api/ (client.ts, schema.ts generated), components/, App.tsx
data/                       provided input (unchanged)
docs/                       PLAN.md, DATA_FINDINGS.md, AI_COLLABORATION.md
Dockerfile, docker-compose.yml, README.md
```

## 8. Testing strategy

Coverage percentage is not graded, so tests go where correctness matters:

1. **Normalize unit tests:** `03-15/2025`, `null` time, `19:00Z` → 15:00 EDT, `[at]` email, `"Multiple"`, `"2025-03-14T20:00"`.
2. **Dedupe tests:** CAL-A5 and CAL-A6 grouped with A6 as primary; CAL-A3 and CAL-A18 **not** grouped.
3. **Merge tests:** status mapping (`Completed` vs `confirmed` = compatible), cancelled-wins rule, location grading, time tolerance.
4. **Golden test:** the full pipeline on the provided data matches the expected reconciliation in
   [DATA_FINDINGS.md](DATA_FINDINGS.md). This is *our* reconciliation, one defensible answer, not the only one.
5. **Robustness tests (to show nothing is hardcoded):**
   - Shuffling the input order gives an identical result.
   - Removing CAL-A6 makes CRM-1005 match CAL-A5 instead.
   - Changing the business time zone changes the CRM-1004 time conflict accordingly.
6. **API tests:** list filters, 404 for unknown id, re-sync.

## 9. Phases and time budget (estimates; actual time goes in the README)

| # | Phase | Est. |
|---|---|---|
| 0 | Data audit and docs (this plan, findings) | 1.0 h |
| 1 | Backend scaffold, models, config, adapters | 0.5 h |
| 2 | Normalization and tests | 1.0 h |
| 3 | Dedupe, matcher, merge, golden tests | 2.0 h |
| 4 | REST API and tests | 0.5 h |
| 5 | React UI (list, detail, report), generated types | 1.5 h |
| 6 | Docker / single command, clean-clone check | 0.5 h |
| 7 | README final pass, AI collaboration log | 1.0 h |
| | **Total** | **~8 h** |

**Definition of done:** a clean clone runs with `docker compose up --build`; `pytest` passes; every record in the input
appears in the UI (as a merged, single-source, or superseded record); every conflict and issue in DATA_FINDINGS can
be seen in the UI; the README matches the code.

### Review gate before advancing a phase

The implementation plan was reviewed by the agents and by me before work began. At the end of each phase, the Planner
reviewed the implementation and the Tester's report, the Tester independently re-ran the relevant checks, and I
reviewed the result against the requirements and supplied data. A phase moved forward only after all three reviews
were complete and any justified fixes had been applied.

## 10. Plan changes during implementation

§1–§9 are the plan as written before coding and are kept unchanged on purpose. This section records every change
made while implementing, grouped by phase. The phases were re-split from §9: 1 scaffold and normalization, 2 dedupe
and matching, 3 merge and pipeline, 4 REST API, 5 UI, 6 Docker, 7 docs. Each smaller phase had its own exit tests.

### P1: Normalization

- **Two new issue codes.**
  - `VALUE_UNRECOGNIZED`: a status or meeting type outside the known vocabulary, or a field of the wrong JSON type.
  - `ID_INVALID`: a missing or repeated source id.

  Both keep the record instead of dropping it.
- **Adapters guarantee unique source ids.** A missing id becomes `<SOURCE>-ROW-<index>`, and a repeated id gets a
  `~<index>` suffix. The normalizer reports either case as `ID_INVALID`, so every record stays addressable.
- **`MISSING_FIELD` severity is fixed per field.** §3.1 said only "where the field matters".
  - **CRM:**
    - error: `meeting_date`;
    - warning: `meeting_time`, `subject`, `relationship_owner` and `status`; also `client_name` and
      `client_company` unless the meeting type is Internal, and `location` for In-Person meetings only;
    - info: `notes` and `created_at`.
  - **Calendar:**
    - error: `start_time`;
    - warning: `title`, `organizer`, `attendees` and `status`;
    - info: `end_time`, `location`, `description` and `created_at`.
- **`is_internal` can be unknown.** It is `null`, rather than a guess, for a CRM record whose meeting type is missing
  or unrecognized, and for a calendar record with no valid email address at all.
- **Small normalization choices.**
  - CRM meeting type `on-site` is accepted as in-person.
  - A date-only `created_at` is treated as unparseable (info).
  - A naive `created_at` is read in the business zone, then converted to UTC.
- **Out-of-range timestamps are unparseable.** Every emitted datetime must be representable in both the business
  zone and UTC (year 9999 or year 1 is not), so later stages can compare and convert without overflow.
- **DST edge cases use fold=0.** Wall times that don't exist or occur twice take the offset in effect before the
  change. No issue is raised.
- **An unrecognised status is treated as absent.** A status such as "Postponed" makes the field `missing`, and the
  other source's status is shown. This is a known limitation.

### P2: Dedupe and matching

- **Dedupe constants.**
  - Starts at most 60 min apart.
  - Title similarity at least 0.8, or a shared external person.
  - Missing evidence means "not a duplicate".
  - `POSSIBLE_DUPLICATE` goes on superseded records only.
- **Title similarity** is the overlap coefficient over stopword-filtered tokens.
  - Tokens of 4+ characters match by prefix.
  - Uppercase acronyms expand (`QBR` ↔ Quarterly Business Review). Some true pairs share no literal words.
  - Acronyms expand only through ordinary words of 3+ letters, never through another acronym or a fragment, so "LP"
    no longer matches "LPAC Prep".
  - Two limitations are accepted. Unrelated words with the right initials still match ("LP Call" / "Lunch Plans"),
    and nested acronyms are not modelled, so 1013/A14 matches at 0.6375.
- **People signal tiers:** client among attendees 1.0; client absent but owner present 0.25; no named client and
  owner present 0.5; otherwise 0.
- **Company signal:**
  - a distinctive company word that starts the first label of an attendee's domain ("acme" fits acmecap.com, "art"
    does not fit smartcap.com), or equals a calendar title word;
  - two internal meetings count as 1.0.
- **Location signal tiers:**
  - contained 1.0, overlapping wording 0.7;
  - otherwise same mode 0.6, different mode 0, unknown 0.3.
  - Missing time, title or company scores a neutral 0.5. The weights are unchanged from §3.3.
- **Location identifiers must agree.** Single-character or digit-bearing words ("Room A", "30th Floor") that differ
  on both sides block the 0.7 overlap tier, so different rooms on one floor aren't graded similar. The comparison is
  strict: "30th Floor" and "Floor 30" count as different. This is an accepted limitation.
- **All time differences are computed in UTC** (`minutes_between`). Subtracting two datetimes in the same `ZoneInfo`
  gives the wall-clock difference, which is wrong across a DST change.
- **Time-signal reasons name the side that is unknown:** CRM, Calendar or both.
- **`MatchResult.candidates`** keeps every scored pair, not just the accepted ones, for explanations.

### P3: Merge and pipeline

- **Two field statuses for absence.**
  - `single_source`: only one system can hold the value (a CRM-only field, a calendar-only field, or any field of a
    one-source meeting).
  - `missing`: a system that could hold the value doesn't.
- **Status values keep the source words** ("Completed" / "confirmed"), while the shown value is canonical.
- **New `meeting_link` field.** The calendar link is preferred, and different links are a low conflict.
- **Owner vs organizer is never a conflict:** they are different roles.
- **Start and dates.**
  - Different dates are a conflict even when the CRM time is unknown.
  - Equal dates with an unknown time count as `missing`.
  - A side whose time is unknown carries its bare date (`YYYY-MM-DD`) in `values`, so a "dates differ" conflict can
    show both dates.
- **Location grading is separate from match similarity.**
  - It does not reuse the 0.7 overlap tier: differently worded places count as similar only when they share a
    distinctive word (generic words such as office, room and floor are ignored).
  - Different identifiers are a high conflict.
  - The "different virtual platform" rule applies only when both location strings themselves read as virtual (added
    in P7, so that "NYC Office" on a meeting typed Virtual is graded as a place).
  - URLs are ignored when looking for room/floor identifiers and shared words (added in P7.1), so a Zoom meeting id
    is not read as a floor number.
- **Each disagreement is counted once.**
  - A mode conflict carries `related_fields=["location"]`, and location gets no conflict entry of its own.
  - Likewise, when both sides are virtual and their links differ, the `meeting_link` conflict carries the location.
  - Mode and link are graded before location.
- **Absence by design reads "not applicable: ...".** A virtual side with no location, or an in-person side with no
  link, keeps status `missing`, but the reason says the absence is expected. It is neither an issue nor a conflict.
- **A placeholder client is explained:** the `client_name` reason says the CRM value is a placeholder.
- **Meeting ids** hash the primary records' `"<source>:<id>"`.
  - Superseded duplicates don't change an id.
  - A CRM and a calendar record that share an id string can't collide.
  - Superseded records are keyed by (source, id) inside the pipeline for the same reason.
- **Pipeline invariants raise `RuntimeError`** (not `assert`, so they also run under `python -O`). They fire if any
  input record is lost or duplicated, meeting ids collide, or issue counts disagree.
- **Single-source wording** (P4 and P5 reviews).
  - A value in a one-source meeting reads "only in the CRM (CRM-only meeting)".
  - A field the meeting's own system left empty reads "the calendar record has no value".
  - A field only the other system records reads "not recorded (calendar-only meeting)".

### P4: REST API

- **List vs detail payloads.** `GET /api/meetings` returns compact `MeetingSummary` rows in a `MeetingList`
  wrapper (`items`, `total`). `GET /api/meetings/{id}` returns the full `UnifiedMeeting`.
- **Extra list filters** beyond §5.
  - `severity`, `issue_code`, and `date_from` / `date_to`. The date bounds are inclusive, and meetings without a date
    are excluded once a bound is set.
  - `q` searches both sources' title, notes, client, company, owner, location and attendees, plus meeting, record and
    duplicate ids.
- **A reversed date range is a standard 422.** `date_from > date_to` gives FastAPI's list-shaped `detail` on
  `("query", "date_to")`. It is checked before the store, so it works even with no data.
- **Degraded mode: a failed sync keeps serving the last good data.**
  - The store swaps immutable snapshots atomically.
  - `POST /api/sync` returns 503, with a detail that ends "The previous data is still being served." or "No data is
    available yet."
  - `/api/health` reports `degraded` with the error.
  - Startup survives a failed first sync: data endpoints return 503 and health explains why.
- **No server paths in API output.** Errors and `settings` show file basenames only; the full path and traceback go
  to the server log.
- **Typed OpenAPI.**
  - Explicit `operation_id`s (`health`, `listMeetings`, `getMeeting`, `getSyncReport`, `runSync`) name the generated
    client functions.
  - `FieldValue.values` is a `SourceValues {crm, calendar}` model.
  - Error responses use an `ErrorDetail` model.
  - `Conflict.related_fields` is marked required.
- **No CORS:** the Vite dev server proxies `/api`, and Docker serves the UI from the same origin.

### P5: UI

- **Frontend types come from a committed snapshot.**
  - `frontend/openapi.json` is written by `backend/scripts/export_openapi.py`, and a pytest fails if it drifts.
  - `npm run gen:api` turns it into `src/api/schema.ts`, so the frontend builds without a running backend.
- **A minimal frontend.**
  - No router, data-fetching library, UI kit or ESLint.
  - View state lives in the URL query string; a small `useApi` hook handles aborts.
  - Filtering is server-side.
  - Times are shown in the business time zone from the sync report. The header names the zone only once it is known.
  - Match-signal weights shown in the UI mirror `matcher.py`.
- **Tooling deviations.**
  - TypeScript is pinned to 5.9, because `openapi-typescript` 7 peers on TS 5.
  - `@types/node` is added for `vite.config.ts`.
  - Date-times use `Intl` component options, because `dateStyle` cannot be combined with `timeZoneName`.
  - `src/test/setup.ts` registers Testing Library cleanup and a no-op `scrollIntoView`, because vitest globals are off
    and jsdom has no layout.
- **Review fixes (P5–P7).**
  - The list and detail panes scroll independently.
  - Opening a meeting resets the detail pane to the top, and a deep-linked meeting's row is scrolled into view.
  - Conflict cards format times like the field table and use field display names.
  - Single-source meetings get a "Matching" heading.
  - The "N conflicts" and "N issues" chips link to their sections.
- **Ruff is pinned** in `backend/pyproject.toml`: py312, line length 120, rules E, F, I, B, UP and RUF. It is in the
  dev extras.

### P6: Docker

- **FastAPI serves the built SPA.**
  - A catch-all route is registered after the API.
  - Deep links get `index.html`, and `/assets` is a static mount.
  - Other files in the build are served only if they resolve inside it.
  - `/api/*` is always JSON, including a JSON 404.
  - The catch-all is excluded from the OpenAPI schema.
- **`FRONTEND_DIST`** defaults to `frontend/dist` when it exists, so a local `npm run build` is served by plain
  uvicorn too. Without a build, `/` redirects to `/docs`.
- **An empty environment value means the default,** so Compose can pass `${VAR:-}` through.
- **Image and Compose.**
  - The data is baked into the image and also mounted read-only from `./data` (edit and re-sync without a rebuild).
  - The container runs as non-root uid 10001.
  - The healthcheck passes only while `/api/health` reports `status == "ok"`.
- **Python 3.12 verified** by running the full backend suite and ruff in a throwaway `python:3.12-slim` container.

### Outcome

All phases were delivered, and the §9 definition of done is met item by item:
- **Clean clone:** `docker compose up --build` from a clean copy reaches healthy and serves the UI, API and `/docs`.
- **Tests:** `pytest` passes, both locally and on Python 3.12 in a container.
- **Every input record appears:** each of the 42 records is in the output as matched, single-source or superseded.
  The pipeline enforces this.
- **Every conflict and issue is visible:** each one in DATA_FINDINGS appears in the UI and is pinned by the golden
  test.
- **README matches the code:** every command and number in it was re-run in the final phase.
