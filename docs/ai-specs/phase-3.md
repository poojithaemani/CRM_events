# PHASE 3 SPEC (from Planner) — P2 fix-ups + merge + pipeline

Phase 2 APPROVED (all 4 implementer deviations accepted; identifier veto reused in P3). Do section A first.

## A. Phase 2 fix-ups
F1 — CHANGE: in reconcile/common.py, a token run used for acronym expansion (rules 2 & 3 of B.3) must consist only of NON-acronym tokens each of length ≥ 3. Keeps DD = due diligence, QBR = quarterly business review; kills LP ↔ "lpac prep" and expansions through short tokens ("up", "co"). Document limitation: "LP Call" vs "Lunch Plans" still matches (title is only 0.25 weight). Nested acronyms (LPAC = LP+Advisory+Committee) NOT modelled (would be single-record tuning).
  Recomputed: 1013/A14 title = 0.25 → total 0.6375 (still accepted, +0.0875 over threshold); reason "titles share: prep". 1004/A4 stays 0.8667, 1019/A22 stays 0.8250.
  Update pins/margins: 1013/A14 ≈ 0.6375; margin asserts → min accepted ≥ 0.60 (actual 0.6375), max rejected ≤ 0.45 (actual 0.385 1017/A19).
  Tests: title_similarity("LP Advisory Committee Prep","LPAC Prep Working Session") == 0.25; DD still expands; "LP Call"/"Lunch Plans" pinned with a comment as documented limitation. PLAN §10 entry. (README limitations in P7 will note 1013/A14 matches with lower confidence on people/time/location.)
F2 — ACCEPT strict identifier veto ("30th Floor" ≠ "Floor 30"); one line in §10 limitations.
F3 — CHANGE: company token matches domain only if it is a PREFIX of the domain's first label (meridian→meridiancap) or equals a title token; plain substring no longer enough. No pinned scores change. Test: "art" does not match smartcap.com; "smart" does.
F4 — FIX wording: "CRM time unknown (neutral)" / "Calendar time unknown (neutral)" / "both times unknown (neutral)".
F5 — NEW DST correctness: subtracting two aware datetimes sharing the SAME ZoneInfo gives wall-clock difference. All time differences must be a.astimezone(UTC) − b.astimezone(UTC). Add helper minutes_between(a, b) -> float in reconcile/common.py; route matcher.time_score and dedupe through it. Test: 2025-03-09 01:30 and 03:30 America/New_York → 60 min, not 120.
F6 — NEW test: shuffle match() inputs directly (10 seeds) → identical MatchResult.model_dump().

## B. PHASE 3: merge + pipeline

### B.1 Files
backend/app/models.py + FieldValue, MeetingFields, Conflict, SourceRef, DuplicateRef, UnifiedMeeting, SyncCounts, SyncReport
backend/app/reconcile/merge.py (field merge + grading + conflicts)
backend/app/reconcile/pipeline.py (reconcile() pure + run_pipeline() adapters→normalize→reconcile)
backend/app/reconcile/__init__.py also exports reconcile, run_pipeline
backend/tests/test_merge.py (synthetic), test_golden.py (full pipeline vs DATA_FINDINGS §3), test_robustness.py
NOT this phase: store, API, main.py.

### B.2 Models
```python
FieldStatus = Literal["agree","compatible","conflict","missing","single_source"]
FieldScalar = str | bool | list[str] | None   # datetimes as ISO-8601 strings with offset
class FieldValue(BaseModel):
    value: FieldScalar                 # shown value
    source: Source | None              # source of shown value (None if value None)
    values: dict[Source, FieldScalar]  # always both keys "crm" and "calendar"; None where absent
    status: FieldStatus
    reason: str                        # one plain-English sentence, never empty
class MeetingFields(BaseModel):        # explicit for OpenAPI typing; all FieldValue
    title; start; end; client_name; client_company; owner; mode; location; meeting_link; attendees; status; notes; is_recurring
class Conflict(BaseModel):
    field: str                         # "start","mode","status","location","meeting_link"
    related_fields: list[str] = []     # e.g. ["location"] when mode conflict explains location
    severity: Literal["high","low"]
    crm: str | None; calendar: str | None; shown: str | None
    newer_source: Source | None        # created_at hint; None if either missing or equal
    message: str
class SourceRef(BaseModel): system: Source; id: str; created_at: dt.datetime | None; raw: dict[str, Any]
class DuplicateRef(BaseModel): system: Source; id: str; primary_id: str; reason: str; created_at: dt.datetime | None; raw: dict[str, Any]
class UnifiedMeeting(BaseModel):
    id: str
    match_status: Literal["matched","crm_only","calendar_only"]
    confidence: float | None; match_reasons: list[str]; score_breakdown: ScoreBreakdown | None
    date: dt.date | None; start: dt.datetime | None; end: dt.datetime | None   # shown-value conveniences
    title: str | None; status: CanonicalStatus
    fields: MeetingFields
    conflicts: list[Conflict]; issues: list[Issue]
    sources: list[SourceRef]           # crm first, then calendar
    duplicates: list[DuplicateRef]
class SyncCounts(BaseModel):
    crm_records; calendar_records; meetings; matched; crm_only; calendar_only; superseded; conflicts_high; conflicts_low; issues  # all int
class SyncReport(BaseModel):
    generated_at: dt.datetime          # UTC
    counts: SyncCounts
    unmatched_crm: list[str]; unmatched_calendar: list[str]
    duplicate_groups: list[DuplicateGroup]
    issue_counts: dict[str, int]       # by code, sorted keys
    settings: dict[str, Any]           # business_tz, thresholds, window, tolerance, internal_domains, data paths (str)
    assumptions: list[str]             # short fixed sentences: tz assumption, precedence, created_at is a hint, notes not parsed, recurrences not expanded
```

### B.3 Field merge rules (merge.py)
Status assignment for every field: values filled for both systems; absent = None or empty list.
- Both absent → missing (reason "neither source has a value", or "no client (internal meeting)" when CRM internal).
- Field only one system can record (calendar-only: end, attendees, is_recurring; CRM-only: client_name, client_company) or meeting is single-source → single_source if present else missing.
- Both systems can record and only one present → missing (reason names the absent side). Merge raises NO issues (normalization already did).
- Both present → grade:
| Field | Shown (precedence) | Grading when both present |
|---|---|---|
| title | CRM, fallback Cal | agree if equal after casefold+collapse whitespace, else compatible ("free-text wording differs; both shown"). NEVER conflict |
| notes | CRM notes, fallback Cal description | same as title |
| owner | CRM owner, fallback Cal organizer | agree if owner_key equal; else compatible ("relationship owner and organizer are different roles; <crm owner_key> attends" / "does not attend"). NEVER conflict |
| start | Cal, fallback CRM; ISO in business tz | Δ = abs(minutes_between). Δ=0 agree; 0<Δ<tolerance compatible ("within N-min tolerance"); Δ ≥ TIME_CONFLICT_TOLERANCE_MIN → conflict high. If CRM time unknown but both dates known and differ → conflict high ("dates differ"); CRM time unknown and dates agree → missing |
| end | Cal | calendar-only |
| mode | Cal, fallback CRM (when not unknown) | both known: equal agree, differ conflict high; one unknown → missing |
| location | Cal, fallback CRM | B.4 |
| meeting_link | Cal, fallback CRM | equal agree; else conflict low |
| attendees, is_recurring | Cal | calendar-only |
| client_name, client_company | CRM | CRM-only |
| status | value canonical; values = each source's RAW word ("Completed"/"confirmed") | either side cancelled and other not → value cancelled, source = cancelling side, conflict high ("cancelled in CRM; still active in calendar"). Same canonical + same raw casefold → agree. Same canonical, different raw → compatible ("Completed is a confirmed meeting that has taken place"). Different canonical otherwise → CRM value, conflict low. One side unknown → the known side, missing |
Top-level title/start/end/status mirror shown values. date = shown start's date in business tz, else CRM date, else Cal date.

### B.4 Location grading — do NOT reuse the 0.7 match tier
Matching asks "probably the same meeting?"; grading asks "would someone go to the wrong place?". Using reconcile.common location tokens (LOCATION_STOPWORDS, no single letters):
1. Either side absent → missing (1007/A8, 1014/A15, 1018/A21; mode graded separately).
2. Token strings equal → agree.
3. Word-boundary containment → compatible ("one is more specific").
4. Both modes known and differ → location status conflict but NO separate Conflict entry; the mode Conflict gets related_fields=["location"]; location reason "follows from the in-person vs virtual conflict". Each disagreement counted once.
5. Both virtual → conflict low ("different virtual platform or link").
6. Identifier tokens (single char or contains a digit) on both sides and differ → conflict high ("different room/floor").
7. Distinctive tokens = location tokens − GRADING_STOPWORDS {"office","room","floor","conference","hq","suite","building","main"}; overlap → conflict low ("wording differs but overlaps"); else conflict high ("different places").

### B.5 Conflicts
One Conflict per field with status conflict (except location explained by mode, B.4 step 4). crm/calendar/shown are display strings (ISO for start; source values for mode/location/status; mode conflict's CRM string includes its location, e.g. "in_person (NYC Office - 30th Floor)"). newer_source = later created_at; None if either missing or equal; hint only, never changes shown value. Concrete messages e.g. "start differs by 60 min: CRM 14:00, Calendar 15:00 (EDT)". Sort by (severity high first, field).

### B.6 Meeting assembly + pipeline (pipeline.py)
```python
def meeting_id(member_ids: list[str]) -> str   # "mtg_" + sha1("|".join(sorted(member_ids)).encode()).hexdigest()[:10]; members = matched/single primary ids only
def merge_matched(crm, cal, cand: MatchCandidate, superseded: list[NormalizedEvent], settings) -> UnifiedMeeting
def merge_single(event, superseded: list[NormalizedEvent], settings) -> UnifiedMeeting
def reconcile(crm_events, cal_events, settings, now: dt.datetime | None = None) -> tuple[list[UnifiedMeeting], SyncReport]  # pure
def run_pipeline(settings, now=None) -> tuple[list[UnifiedMeeting], SyncReport]   # adapters -> normalize_all -> reconcile
```
Steps: dedupe per source → match primaries → a meeting per match, per unmatched CRM primary, per unmatched Cal primary → attach superseded to the meeting containing their primary_id, USING THE COPIES FROM DedupeResult.superseded (so A5's POSSIBLE_DUPLICATE reaches output) → matched meetings: confidence=cand.score, match_reasons=cand.reasons, score_breakdown=cand.breakdown; single: None/[]/None → meeting issues = all member + superseded-copy issues sorted by (source, source_id, code, field or "") → meetings sorted by (date is None, date, start is None, start in UTC, id) → now defaults to datetime.now(UTC), used only for generated_at.
Invariants (assert in reconcile + tests): every input source_id appears EXACTLY ONCE across all sources+duplicates; meeting ids unique; counts.issues == Σ len(m.issues).
DST (deferred m3): nonexistent/ambiguous wall times resolved by zoneinfo fold=0; document in parse_datetime docstring and §10; no issue code.

### B.7 Expected golden output
| # | CRM | Cal | Status | Conflicts (field, severity, newer_source) | Issue codes (sorted) | Superseded |
|---|---|---|---|---|---|---|
| 1 | 1001 | A1 | matched | — | — | — |
| 2 | — | A3 | calendar_only | — | — | — |
| 3 | 1002 | A2 | matched | (mode, high, crm) related [location] | — | — |
| 4 | 1004 | A4 | matched | (start, high, crm) 60 min | TIMEZONE_EXPLICIT | — |
| 5 | 1003 | — | crm_only | — | — | — |
| 6 | 1006 | A7 | matched | — | — | — |
| 7 | — | A11 | calendar_only | — | FORMAT_INCONSISTENT, MISSING_FIELD×3 | — |
| 8 | 1008 | A9 | matched | — | DATE_REPAIRED | — |
| 9 | 1005 | A6 | matched | (start, high, calendar) 30 min | POSSIBLE_DUPLICATE | CAL-A5 |
| 10 | — | A18 | calendar_only | — | — | — |
| 11 | 1007 | A8 | matched | — | MISSING_FIELD | — |
| 12 | 1009 | A10 | matched | (status, high, crm) | — | — |
| 13 | 1010 | — | crm_only | — | MISSING_FIELD | — |
| 14 | 1011 | A12 | matched | — | — | — |
| 15 | 1012 | A13 | matched | — | — | — |
| 16 | 1013 | A14 | matched | — | — | — |
| 17 | 1014 | A15 | matched | — | MISSING_FIELD | — |
| 18 | 1018 | A21 | matched | — | — | — |
| 19 | 1015 | A16 | matched | — | EMAIL_REPAIRED | — |
| 20 | 1016 | A17 | matched | (start, high, calendar) 120 min | — | — |
| 21 | — | A19 | calendar_only | — | — | — |
| 22 | 1017 | A20 | matched | (location, low, crm) | EMAIL_INVALID, PLACEHOLDER_VALUE | — |
| 23 | 1019 | A22 | matched | — | — | — |
| 24 | 1020 | — | crm_only | — | — | — |
Totals: 24 meetings (17/3/4), 1 superseded, 5 high + 1 low conflicts, 13 issues (MISSING_FIELD 6; DATE_REPAIRED, TIMEZONE_EXPLICIT, FORMAT_INCONSISTENT, EMAIL_REPAIRED, EMAIL_INVALID, PLACEHOLDER_VALUE, POSSIBLE_DUPLICATE 1 each).
Why no other conflicts: mode — all other pairs equal or one unknown (1014/A15 → missing); "HQ - Room 4A", "Conference Room B" infer in_person. start — all others Δ=0 except 1007 (CRM unknown, dates agree → missing). status — all others canonical confirmed. location — 1001, 1011, 1012, 1015 containment (compatible); 1004, 1005/A6, 1006, 1008, 1009, 1013, 1016, 1019 equal; 1007, 1014, 1018 missing; 1017 step 7: {palm, dc} vs {palm, restaurant} share "palm" → low. title/notes/owner never conflict.
Field spot checks (pin in test_golden.py): 1001 location compatible; status compatible with values {"crm":"Completed","calendar":"confirmed"}. 1002 mode value virtual, source calendar, conflict; location status conflict, shown "Zoom - https://zoom.us/j/98765432100". 1004 start value "2025-03-13T15:00:00-04:00" source calendar, CRM value "2025-03-13T14:00:00-04:00". 1007 start status missing, value from calendar 15:00; mode agree; status compatible (Scheduled). 1009 status value cancelled, source crm, conflict; notes passed through unchanged. 1011 location compatible; title compatible. 1012 location compatible; mode agree. 1013 owner compatible with values "Sarah Chen"/"priya.sharma@firma.com". 1017 client_name missing; client_company single_source "Fund VII Investors"; location value "The Palm Restaurant". Meeting 9: duplicates[0].id == "CAL-A5", primary_id == "CAL-A6". Every single-source meeting: confidence None, no conflicts.

### B.8 Tests
test_merge.py (synthetic via tests/helpers.py factories): time boundary Δ 0 agree / 14 compatible / 15 conflict high / 16 conflict, and with tolerance 30; DST 2025-03-09 01:30 vs 03:30 NY → Δ 60 → conflict; CRM time unknown + dates differ → conflict "dates differ"; status: Completed vs confirmed compatible; Cancelled vs confirmed (both directions) → cancelled + high; both cancelled agree; Tentative vs confirmed → CRM value + low; unknown vs confirmed → missing; location: containment compatible; "Conference Room A" vs "HQ - Conference Room B" high (identifier); "Boston Office" vs "NYC Office - 12th Floor" high (different places); "The Palm - DC" vs "The Palm Restaurant" low; "Zoom" vs "Microsoft Teams" low (virtual); in-person vs Zoom → one mode Conflict with related_fields==["location"] and location status conflict without its own entry; title/owner differences never conflicts; calendar-only/CRM-only fields single_source/missing correct; meeting_id ignores member order; newer_source None when created_at missing.
test_golden.py: B.7 table encoded as data, compared row by row (members, status, (field, severity, newer_source) conflict tuples, sorted issue codes, superseded ids); totals, SyncReport.counts and issue_counts exact; spot checks above.
test_robustness.py: conservation (42 ids exactly once); shuffle 10 seeds over input record lists → identical model_dump of meetings + report (generated_at fixed via now) and identical meeting ids; remove CAL-A6 → meeting 9 becomes 1005+A5 with a new id, start conflict gone (A5 11:00), no POSSIBLE_DUPLICATE, totals 24 meetings / 4 high; TZ America/Chicago → 1004/A4 start agree, 4 high total; UTC → 1004/A4 start conflict Δ 300; other 16 pairs and other conflicts unchanged in both; opaque ids: rename all raw ids before normalize → same structure (conflict tuples + issue codes per meeting mapped back); fuzz: each P1 fuzz-mutated record appended to real inputs → reconcile doesn't raise, conservation holds; dateless record stays single-source, sorted last.

### B.9 PLAN §10 entries Implementer must add
F1–F5; new field statuses single_source vs missing and how assigned; location grading separate from match similarity with GRADING_STOPWORDS; mode conflict explains location (counted once); status values show raw source words; meeting_link field added; owner never a conflict; CRM date differences are conflicts even when CRM time unknown; DST fold=0; meeting ids from primary ids only.

### B.10 Commands (Git Bash, from backend/)
```bash
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m pytest -q tests/test_golden.py tests/test_robustness.py tests/test_merge.py -v
.venv/Scripts/python -c "from app.config import get_settings as g; from app.reconcile import run_pipeline; ms,r=run_pipeline(g()); print(r.counts.model_dump()); print(r.issue_counts); [print(m.id, m.match_status, [s.id for s in m.sources], [(c.field,c.severity) for c in m.conflicts], sorted(i.code.value for i in m.issues)) for m in ms]"
```
Expected counts: {'crm_records': 20, 'calendar_records': 22, 'meetings': 24, 'matched': 17, 'crm_only': 3, 'calendar_only': 4, 'superseded': 1, 'conflicts_high': 5, 'conflicts_low': 1, 'issues': 13}
P2 rule still applies: if a golden expectation fails, report field-level detail — do NOT special-case.

## C. Tester checklist (Phase 3)
1. P2 fix-ups: 1013/A14 pinned ≈ 0.6375 with reason "titles share: prep"; margins ≥ 0.60 / ≤ 0.45; DD and QBR expansions still work; LP limitation test present; F3 prefix test ("art" vs smartcap); F4 wording; F5 minutes_between used everywhere + DST 60-min test; F6 match() shuffle test.
2. Full pytest -q green, no skips; all earlier phases pass.
3. One-liner prints exact counts; per-meeting rows match B.7.
4. Golden conflicts exactly 5 high (1002 mode, 1004/1005/1016 start, 1009 status) + 1 low (1017 location) with B.7 newer_source values; 1002 has ONE Conflict with related_fields=["location"].
5. Issues separate from conflicts; A5 POSSIBLE_DUPLICATE on meeting 9; merge raises no new issues.
6. 42 ids each exactly once; meeting ids unique and shuffle-stable.
7. Boundaries: 14 min compatible, 15 conflict; DST spring-forward diff computed in UTC.
8. TZ tests: Chicago removes 1004 conflict, UTC → 300 min; remove-A6 → 4 high.
9. Location grading does not use location_similarity's 0.7 tier; "Boston Office" vs "NYC Office" → high.
10. Code review: merge/pipeline pure (only run_pipeline does I/O); no record ids/names in app/ (test_no_hardcoding passes); deterministic sorting; every FieldValue.reason non-empty; 3.12-safe.
11. PLAN §10 contains B.9 entries.
12. Report: test count, one-liner output, field-level deviations from B.7 with analysis, any rule that looks overfit.
