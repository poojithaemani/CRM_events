# PHASE 2 SPEC (from Planner) — P1 fix-ups + dedupe + matcher

Phase 1 APPROVED. Do section A first, then B.

## A. Phase 1 fix-ups
| ID | Fix | Regression test |
|---|---|---|
| B1 | In parse_datetime wrap `.astimezone(tz)` (OverflowError/ValueError → return "unparseable" result); same around `.astimezone(dt.UTC)` in read_created_at. Failure → DATE_UNPARSEABLE (severity per P1 table), field None. | created_at="9999-12-31T23:59:59" (NY) and created_at="0001-01-01T00:00:00" with BUSINESS_TZ=Asia/Tokyo → no exception, created_at None, one DATE_UNPARSEABLE info. start_time="0001-01-01T00:00:00+14:00" → no exception, DATE_UNPARSEABLE error. Add these values to the fuzz mutation list. |
| m1 | All `\d` regexes ASCII-only (re.ASCII or [0-9]) | parse_time("١٢:٠٠") → (None, False) |
| m2 | extract_url strips trailing `.,;:!?)]}'"` | "see (https://zoom.us/j/1)." → https://zoom.us/j/1 |
| m4 | INTERNAL_DOMAINS set but empty after parsing → ValueError naming the var | INTERNAL_DOMAINS=",," raises |
| m5 | Adapters read encoding="utf-8-sig" | BOM file loads |
| m6 | person_key_from_name docstring: non-decomposable letters (Ø, CJK) dropped; all-such name → None | — |
| m7 | BUSINESS_TZ must be an exact member of zoneinfo.available_timezones() | BUSINESS_TZ=utc raises; UTC ok |
| m8 | .ruff_cache/ in .gitignore | — |
| §10 | One-liners: "on-site" accepted; date-only created_at → unparseable (info); naive created_at read in business tz → UTC | — |
Deferred: m3 (DST nonexistent/ambiguous wall times) → P3; m9 accepted as-is.

## B. PHASE 2: dedupe (within source) + matcher (cross-source)
Merge/pipeline NOT in this phase (P3).

### B.1 Files
backend/app/reconcile/__init__.py (exports dedupe, match)
backend/app/reconcile/common.py (tokenization, similarity helpers, event_sort_key)
backend/app/reconcile/dedupe.py
backend/app/reconcile/matcher.py
backend/app/models.py + DuplicateGroup, DedupeResult, ScoreBreakdown, MatchCandidate, MatchResult
backend/tests/helpers.py (fuzz mutation generator moved from P1 tests; NormalizedEvent factories)
backend/tests/test_similarity.py, test_dedupe.py, test_matcher.py, test_no_hardcoding.py
All matching constants module-level, typed, documented. Only MATCH_THRESHOLD and MATCH_DATE_WINDOW_DAYS come from Settings.

### B.2 Models
```python
class DuplicateGroup(BaseModel):
    source: Source; primary_id: str; superseded_ids: list[str]  # sorted
    reasons: list[str]
class DedupeResult(BaseModel):
    primaries: list[NormalizedEvent]               # sorted by event_sort_key
    superseded: dict[str, list[NormalizedEvent]]   # primary_id -> superseded (sorted by source_id)
    groups: list[DuplicateGroup]                   # sorted by primary_id
class ScoreBreakdown(BaseModel):                   # raw signal values in [0,1] before weighting
    people: float; company: float; title: float; time: float; location: float
class MatchCandidate(BaseModel):
    crm_id: str; calendar_id: str; score: float    # weighted total, rounded 4dp
    breakdown: ScoreBreakdown
    reasons: list[str]                             # one per signal, fixed order: people, company, title, time, location
class MatchResult(BaseModel):
    matches: list[MatchCandidate]                  # accepted, sorted (crm_id, calendar_id)
    unmatched_crm: list[str]; unmatched_calendar: list[str]   # sorted
    candidates: list[MatchCandidate]               # every scored pair in window, sorted (-score, crm_id, calendar_id)
```

### B.3 reconcile/common.py
```python
TITLE_STOPWORDS = frozenset({"a","an","the","and","or","of","for","with","to","on","in","at","by","re","vs","meeting"})
LOCATION_STOPWORDS = frozenset({"the","and","of","at"})   # NO single letters: "Room A" must differ from "Room B"
COMPANY_STOPWORDS = frozenset({"capital","group","partners","holdings","investments","investors","investor",
    "advisors","advisory","ventures","wealth","institutional","management","asset","assets","fund","funds",
    "llc","inc","ltd","co","corp","company","the","and","of","lp"})
PREFIX_MIN_LEN = 4      # tokens >= 4 chars match if one is a prefix of the other
ACRONYM_LEN = (2, 5)    # inclusive
```
- tokens(text, stopwords) -> list[Token]; Token = NamedTuple(text: str, is_acronym: bool). NFKD→ASCII, split on non-alnum, lowercase, drop stopwords, dedupe preserving order. is_acronym iff ORIGINAL token is all-uppercase alphabetic, len within ACRONYM_LEN, AND the whole title is not all-uppercase. (QBR, DD, LPAC, ESG, LP, VII yes; Q1 no; nothing in an all-caps title.)
- tok_eq(a, b): a == b, or both len ≥ PREFIX_MIN_LEN and one startswith the other.
- title_similarity(a, b) -> TitleSimilarity = NamedTuple(score: float|None, evidence: list[str]); score None if either side has no tokens. cov(X,Y) = fraction of X tokens covered; x covered if (1) ∃y: tok_eq(x,y); or (2) x is acronym and some consecutive run of len(x) tokens in Y has initials == x; or (3) x belongs to a consecutive run R in X whose initials equal some acronym y in Y with len(R)==len(y). score = max(cov(A,B), cov(B,A)) (= overlap coefficient without acronyms). evidence: shared tokens + acronym expansions e.g. "qbr = quarterly business review".
- location_similarity(a, b) -> float|None: tokenize with LOCATION_STOPWORDS, join with single spaces; 1.0 if equal or f" {shorter} " in f" {longer} "; 0.7 if token overlap coefficient ≥ 0.5; else None ("no text evidence"); None if either missing.
- company_tokens(company) -> set[str]: tokens minus COMPANY_STOPWORDS, keep len ≥ 3.
- event_sort_key(e) = (e.date is None, e.date or date.min, e.start is None, e.start.astimezone(UTC) if e.start else datetime.min.replace(tzinfo=UTC), e.source_id)

### B.4 reconcile/dedupe.py
```python
DEDUPE_MAX_START_GAP_MIN = 60
DEDUPE_TITLE_THRESHOLD = 0.8
def is_possible_duplicate(a, b) -> tuple[bool, list[str]]
def dedupe(events: list[NormalizedEvent]) -> DedupeResult   # one source per call; ValueError if mixed
```
Pair rule (ALL): same source; both dates known and equal; both starts known and |Δstart| ≤ 60 min; AND (shared external participant (set(a.external_people) & set(b.external_people)) OR title_similarity ≥ 0.8). Any required value unknown → not duplicate (conservative; document in docstring).
Grouping: union-find over qualifying pairs (O(n²) fine), transitive. Primary = max of (created_at is not None, created_at or datetime.min UTC, source_id).
Superseded: return model_copy with one added Issue(code POSSIBLE_DUPLICATE, severity warning, field None, message naming primary + evidence e.g. "possible duplicate of CAL-A6 (created later): same date 2025-03-17; starts 30 min apart; shared external participant kevin.obrien" — id from data at runtime, no literal). Primary gets NO issue. Never mutate inputs. DuplicateGroup.reasons = same evidence strings.
Conservation: len(primaries) + Σ len(superseded values) == len(events).

### B.5 reconcile/matcher.py
```python
MATCH_WEIGHTS = {"people": 0.35, "company": 0.15, "title": 0.25, "time": 0.15, "location": 0.10}  # assert sum == 1
TIME_ZERO_AT_MIN = 180
NEUTRAL = 0.5
def people_score(crm, cal) -> tuple[float, str]
def company_score(crm, cal) -> tuple[float, str]
def title_score(crm, cal) -> tuple[float, str]
def time_score(crm, cal) -> tuple[float, str]
def location_score(crm, cal) -> tuple[float, str]
def score_pair(crm, cal) -> MatchCandidate
def match(crm_events, cal_events, settings) -> MatchResult   # ValueError if wrong source in a list (programmer error)
```
Signals:
- people: ext=set(crm.external_people), cal_p=set(cal.people). ext∩cal_p ≠ ∅ → 1.0. elif ext → 0.25 if crm.owner_key in cal_p else 0.0. else (no known client: internal/placeholder) → 0.5 if crm.owner_key and crm.owner_key in cal_p else 0.0.
- company: if crm.is_internal is True → 1.0 if cal.is_internal is True, 0.5 if cal.is_internal is None, else 0.0. else toks=company_tokens(crm.company); empty → 0.5; 1.0 if any token is a substring of the first label of any cal.external_domains entry OR equals a title token of cal; else 0.0.
- title: title_similarity(crm.title, cal.title).score; None → 0.5.
- time: either start None → 0.5; else max(0, 1 − |Δmin|/180) on aware datetimes.
- location: s = location_similarity(crm.location, cal.location); s not None → s; elif both modes known (≠ unknown): 0.6 if equal else 0.0; else 0.3.
Total = round(Σ weight·signal, 4).
Reasons: one plain-English string per signal naming concrete evidence, e.g. "client david.park is an attendee", "company word 'meridian' in attendee domain meridiancap.com", "both are internal meetings", "titles share: q1, portfolio, review", "qbr = quarterly business review", "starts 60 min apart", "CRM time unknown (neutral)", "locations match (one contains the other)", "in_person vs virtual".
Algorithm: (1) Blocking: candidate iff both dates known and |crm.date − cal.date| ≤ settings.match_date_window_days; dateless record → no candidates → unmatched. (2) Score all, sort (−score, crm_id, calendar_id). (3) Greedy 1:1: accept if score ≥ settings.match_threshold and neither side taken. (4) Build result.
Conservation: 2·len(matches) + len(unmatched_crm) + len(unmatched_calendar) == len(crm_events) + len(cal_events). Cancelled status plays no role.

### B.6 Expected on real data (hand-computed)
Pipeline: dedupe CRM; dedupe Cal; match(crm.primaries, cal.primaries, default settings).
Dedupe: Cal exactly one group {primary CAL-A6, superseded [CAL-A5]}, reasons same date / 30 min / shared kevin.obrien. CRM no groups (1003 & 1006 same date 60 min apart but no shared person/title). CAL-A3/A18 not grouped. CAL-A5 has exactly one new issue POSSIBLE_DUPLICATE; CAL-A6 issues unchanged.
Matches — exactly these 17 (expected scores):
1001/A1 1.0000 | 1002/A2 0.7750 | 1004/A4 0.8667 | 1005/A6 0.8500 | 1006/A7 0.8250 | 1007/A8 0.8017 | 1008/A9 1.0000 | 1009/A10 0.7417 | 1011/A12 0.8333 | 1012/A13 0.9167 | 1013/A14 0.7000 (lowest true pair) | 1014/A15 0.8050 | 1015/A16 0.8333 | 1016/A17 0.8167 | 1017/A20 0.7950 | 1018/A21 0.9600 | 1019/A22 0.8250 (depends on QBR acronym; 0.575 without)
unmatched_crm = [CRM-1003, CRM-1010, CRM-1020]; unmatched_calendar = [CAL-A11, CAL-A18, CAL-A19, CAL-A3] (lexicographic; compare as sets). CAL-A5 not in unmatched (superseded).
Hard negatives (approx abs=0.005): CRM-1003/CAL-A11 0.0300; CRM-1007/CAL-A18 0.2225; CRM-1017/CAL-A19 0.3850 (highest rejected candidate); CRM-1009/CAL-A18 0.3250; CRM-1020/CAL-A22 0.1475.
Margins: min accepted ≥ 0.65; max non-accepted candidate ≤ 0.45.
RULE: if any expected number/pair differs, DO NOT tune weights/constants to force it. Report the full candidate table (signal values for every pair > 0.2) to the Planner — either the hand calc or the implementation is wrong and the Planner decides.

### B.7 Tests
test_similarity.py: tokens("QBR - Q1 Wrap") qbr acronym, q1 not; "BOARD PREP" no acronyms; title_similarity("Quarterly Business Review","QBR - Q1 Wrap").score == 1.0; ("Due Diligence Review","Crestview Holdings - DD Meeting") ≈ 0.667; ("Co-Investment Opportunity","Granite Point - Co-Invest Discussion") ≈ 0.667 (prefix); ("Pipeline Review","Internal Pipeline Review") == 1.0; (None,"x").score is None; ("Follow-up Discussion","Pinnacle Group - Q1 Update") == 0 ("up" must not prefix "update"). location_similarity("HQ - Conference Room B","Conference Room B") == 1.0; ("The Palm - DC","The Palm Restaurant") == 0.7; ("Conference Room A","HQ - Conference Room B") is None; ("Zoom","Zoom - https://zoom.us/j/1") == 1.0. company_tokens("Fund VII Investors") == {"vii"}; company_tokens("Granite Point Capital") == {"granite","point"}.
test_dedupe.py: real-data B.6; inputs not mutated (model_dump before/after); conservation; synthetic via helpers factories: same title same date 3h apart → not grouped; same time different people+titles → not grouped; unknown start → not grouped; A~B, B~C → one group of 3, latest created_at primary; equal created_at → primary deterministic under shuffle; mixed-source list → ValueError.
test_matcher.py: (1) 17 pairs, unmatched lists, pinned B.6 scores, margin assertions. (2) cross-key: CRM-1005 client_key "kevin.obrien" ∈ CAL-A6 people; 1005/A6 people signal == 1.0. (3) reasons non-empty, exactly 5; 1001/A1 reasons mention david.park; 1019/A22 mention qbr. (4) shuffle invariance seeds 0–9 shuffling inputs to both stages: DedupeResult and MatchResult model_dump() identical to baseline. (5) remove CAL-A6: 1005↔A5 ≈ 1.0, no Cal dup groups, A5 no POSSIBLE_DUPLICATE, other 16 pairs unchanged. (6) IDs irrelevant: rename all source_ids to opaque "X1","X2",… in shuffled order via model_copy; mapped back, same pairs. (7) TZ: BUSINESS_TZ=UTC and America/Chicago → same 17 pairs; 1004/A4 ≈ 0.7667 in UTC (Δ300) and ≈ 0.9167 in Chicago (Δ0). (8) MATCH_DATE_WINDOW_DAYS=0 → same 17. (9) dateless record → no candidates, unmatched. (10) all scores and signals in [0,1]. (11) Fuzz: for every P1 fuzz mutation (incl. B1 values) the fuzzed event doesn't raise when scored against every real event of the other source, nor in dedupe([fuzzed] + real same-source); conservation holds in both.
test_no_hardcoding.py: scan app/**/*.py for `CRM-[0-9]|CAL-A[0-9]` and the P1 names/companies regex (case-insensitive) → no hits; "firma.com" only in app/config.py.

### B.8 PLAN §10 entries Implementer must add
- Title similarity = overlap coefficient over stopword-filtered tokens, prefix match for 4+ char tokens, uppercase acronym expansion (QBR ↔ Quarterly Business Review) — needed because 1019/A22 and 1004/A4 share no literal words.
- People tiers 1.0/0.25/0.5/0; company = domain-label substring or title word; internal↔internal counts 1.0.
- Location tiers 1.0/0.7/mode 0.6/0/unknown 0.3; NEUTRAL 0.5 for missing time/title/company; weights unchanged from §3.3.
- Dedupe constants: 60-min gap, 0.8 title threshold; missing evidence ⇒ not duplicate; POSSIBLE_DUPLICATE on superseded only.
- MatchResult.candidates retains all scored pairs for explanation/sync report.

### B.9 Commands (Git Bash, from backend/)
```bash
.venv/Scripts/python -m pytest -q
.venv/Scripts/python -m pytest -q tests/test_matcher.py tests/test_dedupe.py tests/test_similarity.py -v
.venv/Scripts/python -c "from app.config import get_settings as g; from app.ingest.adapters import crm_adapter as c, calendar_adapter as k; from app.normalize import normalize_all as n; from app.reconcile import dedupe, match; s=g(); a=dedupe(n(c(s).fetch(),s)); b=dedupe(n(k(s).fetch(),s)); r=match(a.primaries,b.primaries,s); print(len(r.matches), r.unmatched_crm, r.unmatched_calendar); [print(f'{m.score:.4f}', m.crm_id, m.calendar_id, m.breakdown.model_dump()) for m in r.candidates[:40]]"
```
First line must be: `17 ['CRM-1003', 'CRM-1010', 'CRM-1020'] ['CAL-A11', 'CAL-A18', 'CAL-A19', 'CAL-A3']`

## C. Tester checklist (Phase 2)
1. Fix-ups: regression tests for B1, m1, m2, m4, m5, m7 exist and pass; .ruff_cache/ in .gitignore; m6 docstring; PLAN §10 P1 notes from §A.
2. Full pytest -q green, no skips/xfails; P1 tests still pass.
3. Candidate one-liner prints 17 + exact unmatched lists; scores match B.6 within ±0.005 (if not, check the Implementer reported rather than tuned).
4. Margin: min accepted ≥ 0.65, max rejected ≤ 0.45 (expected 1017/A19 ≈ 0.385).
5. Dedupe: only group A6 ⊃ A5; POSSIBLE_DUPLICATE on A5 only; inputs unmutated; conservation in both stages.
6. Robustness tests present and passing: 10-seed shuffle with full model_dump equality, remove-CAL-A6, ID-renaming, TZ UTC/Chicago, window 0, dateless record.
7. Fuzz covers every field × mutation for both sources (incl. B1 extremes) through dedupe and scoring.
8. test_no_hardcoding.py passes; manual inspection of constants for record-specific words; LOCATION_STOPWORDS has no single letters.
9. Code review: pure functions; deterministic sorting with explicit tie-breaks; no float equality in decisions beyond the rounded score; None/unknown never raises (is_internal, owner_key, start, date, empty people); 3.12-compatible; weights asserted to sum to 1.
10. PLAN §10 contains B.8 entries.
11. Report: test count, candidate table (top 25), any deviation from B.6 with analysis, any rule that looks overfit to this data.
