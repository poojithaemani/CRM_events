# PHASE 7 SPEC (from Planner, with two coordinator corrections marked [COORD]) — P6 fix-ups + docs reconciliation + final README

Phase 6 APPROVED (all 5 deviations accepted; single command proven on a clean copy, healthy, 3.12 suite green).

## A. P6 fix-ups (small; first)
| ID | Change | Test |
|---|---|---|
| UX-1 | Detail summary chips "N conflicts" / "N issues" become in-page links (href="#conflicts", href="#issues") to sections given those ids; the detail pane scrolls to them | vitest: chip is a link with the right href; section has the id |
| UX-2 | On a deep link (?meeting=), scroll the selected list row into view (scrollIntoView({block: "nearest"}) once the list has loaded) | code review; stub scrollIntoView in jsdom and assert it was called |
| UX-3 | Location grading step 5 ("different virtual platform or link") applies only when BOTH location strings infer virtual via infer_mode_from_location; otherwise fall through to steps 6–7 (fixes "NYC Office" vs Zoom reading as a platform difference when CRM meeting_type is Virtual) | unit test; golden output and counts unchanged |
Not reordering detail sections (would invalidate P6 screenshots).

## B. PHASE 7: docs reconciliation + final README
README is the main reviewer document. Every statement TRUE of the code as it stands; every command RUN successfully in this phase. Invent nothing: no time figures, no test counts that can go stale, no features not built.

### B.1 Screenshots
Create docs/screenshots/. Copy from the Tester's P6 folder <temp-dir>\tester\shots-p6\ (actual path redacted), renaming:
- 01-list.png → 01-list.png
- 02-conflict-mode.png → 02-conflict-mode.png
- 04-duplicate-tall.png → 03-duplicate.png
- ui2-1004-conflict-card-tall.png → 04-time-conflict.png
- 10-sync-report.png → 05-sync-report.png
- 12-degraded.png → 06-degraded.png
(Taken from the container before UX-1–3, which only change link styling — still accurate.) Reference with relative paths (docs/screenshots/01-list.png), each with alt text and a one-line caption.

### B.2 README.md (full rewrite keeping what's still true)
Remove the status banner and "(Screenshots to be added.)". GitHub-renderable; TOC anchors must match headings. ~400–550 lines, tables and short paragraphs. Structure:
0. Title, 2–3 sentence summary, screenshot 01. Bold "Result on the provided data": 42 records in → 24 meetings (17 matched, 3 CRM-only, 4 calendar-only), 1 superseded duplicate, 5 high + 1 low conflicts, 13 data-quality issues. Stack bullets.
1. Quick start (Docker): prerequisites (Docker Desktop only); `docker compose up --build`; URL table (UI, /docs, /api/meetings); stop (Ctrl+C / docker compose down); changing settings: `BUSINESS_TZ=America/Chicago docker compose up --build` with observed effect (1004 time conflict disappears → 4 high); empty value = default; edit data without rebuilding: ./data mounted read-only → edit, press Re-sync (or POST /api/sync); CRM-1002 → "Virtual" example and outcome; note "use a copy if you want to keep the originals"; health/degraded paragraph (last good data kept, banner, sync 503, /api/health degraded, container unhealthy). Plus one line: "Submitting as a zip? Exclude ignored files (`git archive` after committing, or delete `.venv`, `node_modules`, `frontend/dist`)."
2. What you'll see — UI tour with screenshots 02–06: table of the five field statuses (agree, compatible, conflict, missing, single_source) with real examples from the data (note "not applicable" reasons use status missing); conflicts vs issues (what/where); provenance (CRM/Calendar badges, Shown + From columns).
3. How it works — update to match code: Normalize (parsing rules; issue-code table with severities per PLAN §10); Dedupe (rule + constants); Match (blocking; signal table with tiers actually used — people 1/0.25/0.5/0; company prefix-of-domain or title word, internal↔internal; title overlap coefficient with prefix and acronym rules; time linear to 180 min, neutral 0.5; location tiers; weights; 0.55 threshold; greedy 1:1) + short table of lowest-confidence true matches and highest rejected candidate with values from the running API / candidate one-liner (1013/A14 ≈ 0.64, 1009/A10, 1002/A2, rejected 1017/A19 ≈ 0.39) to show the margin; Merge (field precedence table, status mapping, location grading steps, ≥ 15 min tolerance, each disagreement counted once via related_fields, stable meeting ids).
4. Key decisions — keep 4.1–4.9, update any that changed; add: snapshot store + degraded mode; one container serving SPA + API; types generated from a committed OpenAPI snapshot guarded by a test; minimal frontend (no router / data-fetching lib / UI kit). Each with a *Trade-off* line.
5. How each data problem is handled — update the table to the actual results.
6. API — endpoints with operationIds; all list filters + semantics; error model (404/503 {"detail": str}, 422 list shape); /docs; one short FieldValue and one Conflict example copied from REAL API output.
7. Configuration — env var table incl. FRONTEND_DIST with defaults matching config.py; blank = default; invalid values fail at startup naming the variable.
8. Running without Docker — Windows Git Bash first (verified): `py -m venv .venv`, `.venv/Scripts/python -m pip install -e ".[dev]"`, `.venv/Scripts/python -m uvicorn app.main:app --reload`, `npm install`, `npm run dev`; macOS/Linux equivalents marked "equivalent, not verified here"; Vite proxy + API_PROXY_TARGET; serving a local build through uvicorn (npm run build → FRONTEND_DIST picked up automatically); regenerating API types (export_openapi.py → openapi.json → npm run gen:api) and the snapshot test that fails on drift.
9. Testing — commands (backend pytest + ruff; frontend typecheck + test + build; the Python 3.12 container command, which MUST include frontend/openapi.json in the tar); table mapping test files to what they prove (golden, robustness: shuffle / remove A6 / tz / opaque ids, fuzz, no-hardcoding, API, frontend mount, snapshot). No exact test counts ("1,100+ backend tests" only if true).
10. Project structure — real tree generated from the repo (exclude caches, node_modules, .venv), incl. backend/scripts/, frontend/openapi.json, docs/screenshots/, docs/ai-specs/.
11. Assumptions — keep 1–6, add: US month-first date fallback; firma.com internal; created_at only a hint; DST fold=0.
12. Known limitations, then next steps — "LP Call"/"Lunch Plans" acronym false match and nested acronyms (LPAC) not modelled → 1013/A14 matches with lower confidence; strict room identifiers ("30th Floor" ≠ "Floor 30"); unrecognised status like "Postponed" treated as absent; CRM-1009 "rescheduled to 3/26" shown verbatim, not interpreted; greedy not optimal assignment; no auth/persistence/manual overrides; recurrences not expanded; single business tz. Then the existing next-steps list.
13. Time spent — table rows: data audit & planning / backend (normalize, reconcile, API) / frontend / Docker / docs & review / **Total**; ALL values `_fill in_`; one line "Filled in by the author; reviewers calibrate to this."
14. AI usage — one short paragraph + 5–6 bullets on the actual workflow (B.5), linking docs/AI_COLLABORATION.md, docs/PLAN.md, docs/ai-specs/.
Fact rules: every number (counts, confidences, image ~240 MB, Python 3.12) from command output produced in THIS phase; every mentioned path exists; every relative link resolves; no @-mentions, no emojis, no absolute local paths.

### B.3 docs/DATA_FINDINGS.md
Keep structure and the "one defensible reconciliation" note. Under the title add: "Status: implemented; §3 is enforced by `backend/tests/test_golden.py`." Check every row of §2.1–§2.4 and §3 against live API output; correct anything no longer exact (e.g. shown values, compatible/agree wording for 1005/A6, how A15 mode is shown); list each fix in the report. In "Hardest pairs" add 3/24 1013/A14 (matches ≈ 0.64 on people/company/time/location; "LPAC" not expanded) and 4/01 1019/A22 (matches via the QBR acronym); add actual confidences for pairs already listed.

### B.4 docs/PLAN.md
§1–§9 untouched (original plan kept on purpose). Restructure §10 into sub-headings by phase (P1 normalization, P2 matching, P3 merge, P4 API, P5 UI, P6 Docker). Merge duplicate bullets (e.g. "Meeting ids hash <source>:<id>" appears twice). Add a final "Outcome" line: all phases delivered; §9 definition of done met, item by item.

### B.5 docs/AI_COLLABORATION.md
Keep Sessions 1–4. Replace the "Implementation sessions" placeholder with:
1. The workflow actually used: one coordinating Claude Code session relayed messages between three agents. Planner wrote each phase spec with exact signatures, rules and expected outputs computed by hand from the data BEFORE code existed (e.g. all 17 match scores predicted to 4 dp, then reproduced by the implementation). Implementer wrote code + tests to the spec. Tester re-ran everything independently in fresh environments, tried adversarial inputs, took headless-browser screenshots. After each phase the Planner reviewed both reports and approved with fix-ups or sent back. Rules held throughout: no record-id logic (enforced by a test); expected values never tuned to fit the code — disagreements analysed, not forced.
2. Table of findings that changed the design (phase, found by, what changed). At minimum: F1 "LP" expanded through "LPAC Prep" giving 1013/A14 a nonsense reason → rule tightened, lower confidence accepted; F5 subtracting datetimes sharing a ZoneInfo gives wall-clock time across DST → all differences computed in UTC; P3-G1 link difference counted twice; P4-B1 "not recorded" on fields that had values; B3 server paths leaking into API errors; inconsistent 422 shape; UI-1 detail pane rendered out of view; ruff "clean" claimed without a pinned config; P1-B1 timestamp overflow crashed normalization; location-grading stopwords ("Boston Office" vs "NYC Office"). Verify each against the spec files.
3. Where I made the decisions — factual, invent nothing: stack (React + TS and FastAPI, over the suggested all-TypeScript stack); no CLAUDE.md; choosing the multi-agent Planner/Implementer/Tester workflow; time-spent figures (to be filled in). [COORD] Do NOT list "approving the phase plan" — the user did not review or approve the Planner's phase breakdown; phases were approved by the Planner agent within the workflow the user requested. Leave a line `_[author: add any other decisions you made]_`.
4. Copy AI planning artifacts into the repo: copy every phase spec in <temp-dir>\specs\ (phase-1.md … phase-7.md) to docs/ai-specs/. REDACT while copying: absolute local paths → repo-relative; temp dir paths → `<temp-dir>`; remove the username and any personal details. Add docs/ai-specs/README.md (5–10 lines). [COORD] It must say accurately: these are the phase specs produced by the Planner agent, as relayed to the Implementer and Tester by the coordinating session (the coordinator condensed the Planner's output into these files and occasionally added clarifications marked or noted inline); kept as relayed apart from the redaction. Do not claim they are the Planner's verbatim text.
"Reflection" stays a placeholder for the author with prompts: where AI saved the most time; where it was wrong or over-confident; what the agent workflow cost vs what it caught; what I'd do differently.

### B.6 Repo hygiene (no git init)
.gitignore add: frontend/.vite/, *.log, .env, .env.*. Leave .vscode/settings.json alone (author's); mention in report. Delete .DS_Store files outside ignored dirs. Don't delete .venv, node_modules, dist, *.egg-info. Privacy grep over the repo (excluding .venv, node_modules, dist, caches) for the local username, the home-directory prefix, `/Users/`, the app-data directory name, the temp-dir name → must find nothing (note: "<local-username>" is the local username). Re-export openapi.json and run all suites one last time after the UX fixes.

### B.7 Commands (Git Bash, repo root) — run and report
```bash
cd backend && .venv/Scripts/python -m pytest -q && .venv/Scripts/python -m ruff check . && cd ..
cd frontend && npm run typecheck && npm test && npm run build && cd ..
docker compose up --build -d   # wait healthy; run README §1/§6 curls; capture FieldValue/Conflict examples
docker compose down
# + the README §9 Python 3.12 container command, verbatim from the README
grep -rIl --exclude-dir={.venv,node_modules,dist,.pytest_cache,.ruff_cache,__pycache__} -e "<local-username>" -e "<home-dir-prefix>" -e "<app-data-dir>" -e "<temp-dir-name>" .   # must print nothing
```

## C. Tester checklist (Phase 7 — final acceptance)
1. P6 fix-ups: UX-1 links work; UX-2 scroll stubbed + tested; UX-3 unit test; golden structure unchanged; all suites green (pytest, ruff, typecheck, vitest, build).
2. Clean-copy walkthrough: copy the repo to a temp dir excluding ignored files; run EVERY README command block exactly as written, in order: Docker quick start + URLs; BUSINESS_TZ example (4 high); edit-data + re-sync example ON THE COPY (stated outcome); dev-mode backend with fresh venv; frontend npm install + npm run dev, proxy works; serving local build through uvicorn; type regeneration; every test command incl. the 3.12 container command. Report any command that fails or needs changing. macOS/Linux variants by reading only.
3. Fact-check the README one claim at a time; list any not verifiable: every number (24/17/3/4/1/5/1/13, confidences, image size, threshold, weights); every env var + default vs config.py; every endpoint + filter vs /openapi.json; every behaviour description (degraded mode, healthcheck, data mount); field-status table examples vs API; project tree vs the real repo.
4. Links: every relative link and image path resolves; TOC anchors match GitHub slug rules; all 6 screenshots exist and show what the captions say.
5. DATA_FINDINGS.md: every §2/§3 row agrees with the API; hardest-pairs confidences match the candidate one-liner.
6. PLAN.md: §1–§9 unchanged (diff vs start of P7); §10 grouped by phase, no duplicate bullets, outcome line present.
7. AI_COLLABORATION.md: workflow description matches what happened; every finding in the table really happened (check against the spec files); no invented user decisions (in particular no "approved the phase plan"); Reflection is a placeholder with prompts; docs/ai-specs/ exists, redacted (privacy grep passes), own README that accurately describes the files as relayed/condensed.
8. README Time spent all placeholders; no emojis, absolute paths, or stale "in progress" text.
9. Hygiene: .gitignore additions present; no stray files (.DS_Store, logs, temp screenshots outside docs/screenshots/); data/ sha256 unchanged; test_no_hardcoding passes; no containers left running.
10. Final verdict: is the submission ready; list what's left for the author (fill in Time spent, write Reflection, review .vscode, commit or zip).
