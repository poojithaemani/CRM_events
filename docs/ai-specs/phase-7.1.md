# PHASE 7.1 SPEC (from Planner) — final small fix-up round

Submission ACCEPTED AS FINAL after this short round. Implementer's P7 deviation (edit-data example changes both meeting_type and location) accepted. Out of scope (cosmetic): natural sort of unmatched ids, location_similarity for two Zoom URLs (negligible), bigger README restructure.

## P7.1 fix-ups (Implementer)
| ID | Change | Acceptance |
|---|---|---|
| R1 (README 3a) | §2 status table single_source row: "every field that the meeting's one record has a value for" (not "every field of a CRM-only meeting") | wording matches API for CRM-1003 (end, location, attendees are missing) |
| R2 (README 3b) | Scope the "not applicable" sentence to MATCHED meetings; add one clause: in single-source meetings, expected absences read "the CRM record has no value" / "not recorded (calendar-only meeting)" | matches API for CRM-1003 location and 1007/A8 location |
| R3 (README 3c) | Reword the 05-sync-report caption to describe only what's visible, e.g. "Sync report: counts, unmatched records, duplicate group and settings" | caption matches image |
| R4 (README) | §1: one sentence explaining the example changes both fields because meeting_type alone leaves a correct high location conflict (office vs Zoom). §8: add "(`--reload` does not watch `frontend/dist`; rebuild to see UI changes)". §9: add test_config.py to the test table | present |
| R5 (optional, light) | Remove only rationale repeated word-for-word between §3 Merge/§4.2 and §1/§4.8 — keep one sentence + a link to the other section. No restructuring; skip if not clearly better | section numbering and TOC anchors unchanged; all links resolve |
| U1 (URL digits) | In grade_location and location_similarity, remove URLs (reuse existing _URL_RE, made importable or wrapped in a helper) BEFORE extracting tokens/identifiers | unit test: CRM virtual "NYC Office - 30th Floor" vs "Zoom - https://zoom.us/j/98765432100" → high conflict, reason contains "different places" and not "room/floor"; unit test: two Zoom URLs with different ids, both virtual → location reason "different virtual platform or link" (low), or if links differ, the meeting_link conflict per P3-G1. Golden output, counts, pinned match scores, and OpenAPI snapshot unchanged |
Then run: backend pytest -q and ruff check .; frontend typecheck, test, build; privacy grep. Report README line count and a diff summary of README changes.

## Tester re-check (short)
1. U1: both new tests pass; test_golden, test_matcher (pinned scores), robustness, snapshot green; full suites green.
2. R1–R3: each reworded sentence checked against live API (CRM-1003, 1007/A8) and the screenshot.
3. R4 additions present; if R5 was done, nothing removed was the only place a fact was stated; TOC anchors and relative links resolve.
4. Re-run the README §1 edit-data example on a temp copy plus one dev-mode command, to confirm nothing in those blocks changed by mistake.
5. Privacy grep empty; data/ sha256 unchanged; no containers running.
6. Verdict: READY, or what blocks.

## Left for the author (not agent work)
Fill in README §13 Time spent; write the Reflection in docs/AI_COLLABORATION.md and complete/delete the `_[author: …]_` line; decide on .vscode/settings.json; commit or zip without ignored files; read the README top to bottom as a reviewer would.
