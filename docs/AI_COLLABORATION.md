# AI Collaboration Log

The brief encourages AI assistance and transparency about it. This log records how I used AI tools on this
assessment: what I asked, what was suggested, what I accepted, what I rejected or changed, and why. It covers the
decisions, not every prompt.

**Tools used**

- **Claude Code (Claude Opus)** in VS Code: data audit, planning, documentation drafts, implementation support.
- **A second AI assistant** (VS Code chat), used as an independent reviewer of the plan.

**Ground rules I worked to**

- AI output is a proposal. I accept a decision only once I understand it and can defend it in the README.
- Factual claims about the data (dates, time zones, record pairings) are checked against the files and then enforced by
  tests, not taken on trust.
- Every reconciliation rule must be general. No logic may be keyed to a specific record ID.

---

## Session 1: Understanding the problem and auditing the data

**Asked:** read the problem statement and both data files, and propose a plan as an experienced full-stack engineer.

**AI contribution:**

- Read every record and produced a pairing table: 17 cross-source matches, 3 CRM-only, 4 Calendar-only.
- Linked each "you'll notice…" bullet in the brief to concrete records:
  - the In-Person vs Zoom conflict (CRM-1002 / CAL-A2)
  - the duplicate within one source (CAL-A5 / CAL-A6)
  - the malformed date (CRM-1008)
  - the null time (CRM-1007)
  - the obfuscated email (CAL-A16)
  - the placeholder client name (CRM-1017)
- Flagged a **daylight-saving trap**. CAL-A4 is the only UTC timestamp (`19:00Z`). DST began 2025-03-09, so it's 15:00 EDT,
  not the CRM's 14:00.
- Flagged a **false-duplicate trap**. CAL-A3 and CAL-A18 ("Weekly Team Sync") look alike, but they are two occurrences
  of a recurring meeting on different dates.
- Proposed a matcher with weighted scores and explanations, field-level rules for choosing the shown value, and
  graded differences (agree / compatible / conflict).

**My decisions:**

- Accepted the audit as the starting point. It is written up in [DATA_FINDINGS.md](DATA_FINDINGS.md), and each claim is
  turned into a test case (PLAN §8) so it is checked by code.
- The DST claim is checked by a unit test (`19:00Z` on 2025-03-13 → 15:00 `America/New_York`), not taken on trust.

## Session 2: What to document

**Asked:** whether a `CLAUDE.md` is worth including alongside the README, or whether a plan and findings are enough.

**AI suggestion:** a README, findings, a plan, an AI collaboration log, and a short `CLAUDE.md` with working guardrails.

**My decision:** **no `CLAUDE.md` for now.** The reviewer-facing documents already cover the guardrails, and an
agent-instruction file I wasn't actively relying on would add little. The README remains the primary document.

## Session 3: Getting an independent second opinion

I gave the plan to a second AI assistant for an independent review, then discussed its feedback with Claude before
deciding.

| Reviewer point                                                          | Outcome                                              | Reasoning                                                                                                                                                                                                                                                                   |
| ----------------------------------------------------------------------- | ---------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Treat "24 unified meetings" as one reasonable answer, not a requirement | **Accepted**                                         | The brief leaves the policy open. The golden test is labelled as _our_ reconciliation, and the findings note where another policy would differ (e.g. CAL-A5/A6).                                                                                                            |
| Make the "no zone means New York" time assumption explicit              | **Accepted**                                         | It is a config value (`BUSINESS_TZ`), listed in the sync report and the README.                                                                                                                                                                                             |
| Separate data-quality issues from cross-source conflicts                | **Accepted, made stricter**                          | Two separate lists in the model and the UI (`issues[]` vs `conflicts[]`). Otherwise missing locations get mixed up with real disagreements.                                                                                                                                 |
| Make the date-match window configurable                                 | **Accepted**                                         | Cheap, and it makes the assumption visible.                                                                                                                                                                                                                                 |
| Make recurring and _cancelled_ meetings hard to merge                   | **Partly rejected**                                  | Recurring: yes, dedupe requires the same date. Cancelled: **no.** CRM-1009 (Cancelled) _must_ match CAL-A10 (confirmed), otherwise the most important status conflict would never be shown. Cancellation should change which value is shown, not whether the records match. |
| "Cancelled wins for 1009, otherwise keep both"                          | **Rejected as worded, replaced with a general rule** | As written it is a rule for one record ID. The general rule is: _cancelled in either source → shown as cancelled and flagged; any other status disagreement → CRM value shown and flagged._                                                                                 |
| Luxon should validate DST                                               | **No longer relevant**                               | The backend moved to Python. `zoneinfo` with IANA zones handles DST, and a unit test covers it.                                                                                                                                                                             |

**A gap neither the first plan nor the review caught** (Claude found it while comparing them): the two sources use
**different status words**. CRM has
Scheduled/Confirmed/Completed/Tentative/Cancelled, and Calendar has confirmed/tentative. Without mapping them to one
vocabulary, CRM-1001 (`Completed`) and CRM-1007 (`Scheduled`) would show as false conflicts against `confirmed`. A canonical
mapping was added (PLAN §3.4), leaving CRM-1009 as the only real status conflict.

## Session 4: Choosing the stack

**AI suggestion:** TypeScript end to end, so types are shared between API and UI.

**My decision:** **React + TypeScript frontend, Python + FastAPI backend.** I prefer Python for the data and reconciliation
logic, and FastAPI gives typed models and OpenAPI docs for free. To keep the type-safety benefit of one
language, the frontend types are generated from FastAPI's OpenAPI schema (`openapi-typescript`).

---

## Implementation sessions

### How the work was organised

Implementation used a multi-agent workflow. One coordinating Claude Code session relayed messages between three
agents:

- **Planner.** Wrote each phase's spec with exact signatures, rules and expected outputs. The expected outputs were
  computed by hand from the data **before the code existed**. For example, all 17 match scores were predicted to 4
  decimal places, and the first implementation reproduced them. The one later change, 1013/A14 from 0.7000 to
  0.6375, came from a deliberate rule fix (F1 below).
- **Implementer.** Wrote the code and tests to the spec, ran every check the spec listed, and reported deviations
  with reasons.
- **Tester.** Re-ran everything independently in fresh environments and ran adversarial checks, such as corrupting
  data files on a copy, making the OpenAPI snapshot stale, and building the Docker image from a clean copy. From the
  UI phase on, it also took headless-browser screenshots.

After each phase the Planner reviewed both reports. The Tester also ran an independent check, and I reviewed the
result before the implementation was allowed to move forward. A phase was advanced only after the agent reviews and
my review were complete; where a finding was technically justified, I accepted it, and where it did not fit the
requirements, I adjusted or rejected it.

Two rules held throughout:

- **No record-specific logic.** `backend/tests/test_no_hardcoding.py` enforces it.
- **Expected values were never tuned to fit the code.** When the code and a hand-computed expectation disagreed, the
  difference was analysed and one side was corrected on its merits.

### Findings that changed the design

| Raised in                      | Finding                                                                                                     | What changed                                                                                                                                      |
| ------------------------------ | ----------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| P1 review (P2 spec, B1)        | Extreme timestamps (year 1 or 9999 shifted across zones) overflowed and crashed normalization               | Conversions are guarded. An unrepresentable value becomes `DATE_UNPARSEABLE`, and such values joined the fuzz list                                |
| P2 review (P3 spec, F1)        | "LP" was expanded through "LPAC Prep", giving 1013/A14 a nonsense title reason                              | Acronyms expand only through ordinary words of 3+ letters. The lower confidence for 1013/A14 (0.6375) was accepted and documented as a limitation |
| P2 review (P3 spec, F5)        | Subtracting two datetimes that share a `ZoneInfo` gives wall-clock time, which is wrong across a DST change | Every time difference goes through one UTC-based helper (`minutes_between`), with a DST regression test                                           |
| P3 design (P3 spec, B.4)       | Reusing the matcher's lenient overlap would grade "Boston Office" vs "NYC Office" as similar                | Location grading is separate from matching and ignores generic words (office, room, floor, …)                                                     |
| P3 review (P4 spec, G1)        | Two virtual meetings with different links were counted twice (link and location)                            | The link conflict carries `related_fields=["location"]`, so each disagreement is counted once                                                     |
| P4 review (P5 spec, B1)        | Single-source meetings said "not recorded" on fields that had values                                        | The wording was reworked, and a golden test checks that no field with a value says "not recorded"                                                 |
| P4 review (P5 spec, B3)        | Server file paths leaked into API errors and the sync report                                                | Clients see basenames only; full paths go to the server log                                                                                       |
| P4 review (P5 spec, 422 shape) | A reversed date range returned a different 422 shape from FastAPI's own                                     | It is raised as a standard validation error on `["query", "date_to"]`                                                                             |
| P5 review (P6 spec, Ruff)      | The Tester found lint findings: ruff had been run without a pinned config                                   | Ruff config is pinned in `pyproject.toml`, and `ruff check .` is clean                                                                            |
| P5 review (P6 spec, UI-1)      | Screenshots showed the detail of a meeting low in the list rendered out of view                             | The list and detail panes scroll independently, and the detail resets to the top                                                                  |

### Where I made the decisions

- **The stack:** React + TypeScript with a Python + FastAPI backend, over the suggested all-TypeScript stack
  (Session 4).
- **No `CLAUDE.md`** (Session 2).
- **The workflow:** choosing to run implementation as the Planner / Implementer / Tester multi-agent workflow
  described above. The agent reviews and my personal review formed the gate before each phase advanced.
- **The review gate:** each phase had to pass the Planner's review, the Tester's independent verification, and my
  own review before work moved to the next phase.
- **The time-spent figures** in the README, based on my actual effort.

## Reflection

AI assistance saved the most time during the initial data audit, implementation scaffolding, test-case generation,
and review of edge cases. It was especially useful for identifying the DST trap, the recurring-event false duplicate,
and the need to separate data-quality issues from cross-source conflicts.

The agents were not treated as authoritative. I reviewed their proposals against the supplied files, selected the reconciliation rules, and verified the results through the golden dataset, targeted tests, the full test suite, linting, the frontend build, and a Docker smoke test.

The implementation plan and each phase were reviewed by the agents and by me before moving forward. Their review
caught issues such as DST-aware time arithmetic, duplicate conflict counting, API error-path leakage, and wording
that incorrectly described fields with values. I accepted changes where they were technically justified and rejected
or adjusted suggestions that did not fit the requirements.

The main limitation of the AI-assisted workflow was that it could confidently produce a plausible but incomplete solution. The final correctness depended on independently checking the source data, running the tests, and reviewing the user-visible behavior.

I would use a similar workflow again, but I would keep the hand-computed expected reconciliation and the personal review as the final authority.
