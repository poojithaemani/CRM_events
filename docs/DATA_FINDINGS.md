# Data Findings

**Status: implemented; §3 is enforced by `backend/tests/test_golden.py`.**

An audit of `data/crm_events.json` (20 records) and `data/calendar_events.json` (22 records), done before writing any
code. It records every anomaly found, how the service handles it, and the reconciliation result we expect. The golden
test is built from this result.

> **This is one defensible reconciliation, not the only correct one.** The brief leaves these cases open on purpose.
> Where another reasonable policy would give a different answer, this document says so.

## 1. Source characteristics

| | CRM | Calendar |
|---|---|---|
| ID | `crm_id` (`CRM-10xx`) | `event_id` (`CAL-Axx`) |
| When | `meeting_date` + `meeting_time`, separate, no zone, **no end time** | `start_time` / `end_time` ISO-8601, mostly no zone |
| Who | `client_name`, `client_company`, `relationship_owner` (names) | `organizer`, `attendees` (emails) |
| Where | `meeting_type` (In-Person / Virtual / Internal) + `location` | `location` free text (rooms, "Zoom", URLs) |
| Status vocabulary | Scheduled, Confirmed, Completed, Tentative, Cancelled | confirmed, tentative |
| Extras | `notes`, `created_at` | `description`, `is_recurring`, `created_at` |

There is no shared ID. Records are linked by date, time, people, company, title and location (see PLAN §3.3).
People are linked through names that are turned into email form: `"Kevin O'Brien"` → `kevin.obrien`.
The internal domain is `firma.com`.

## 2. Anomalies and handling

### 2.1 Malformed or missing fields (→ `issues[]`)

| Record | Field | Value | Handling | Issue code |
|---|---|---|---|---|
| CRM-1008 | `meeting_date` | `"03-15/2025"` | Parsed with the documented fallback format `MM-DD/YYYY` → 2025-03-15 | `DATE_REPAIRED` (warning) |
| CRM-1007 | `meeting_time` | `null` | Time unknown. Matching uses a neutral time score. The shown time comes from the matched Calendar record. | `MISSING_FIELD` (warning) |
| CAL-A4 | `start_time`/`end_time` | `...T19:00:00Z` | The only explicit-UTC values in either file. Converted to the business zone → **15:00 EDT** | `TIMEZONE_EXPLICIT` (info) |
| CAL-A11 | `end_time` | `"2025-03-14T20:00"` (no seconds, unlike all other records) | Valid ISO-8601. Parsed normally and noted. | `FORMAT_INCONSISTENT` (info) |
| CAL-A11 | `attendees`, `location`, `description` | `[]`, `null`, `null` | Kept as a calendar-only meeting. Each field reads "the calendar record has no value". | `MISSING_FIELD` (attendees warning; location, description info) |
| CAL-A15 | `location` | `null` | The mode is shown as virtual from the matched CRM record (status `missing`: only the CRM has a value) | `MISSING_FIELD` (info) |
| CAL-A16 | attendee | `raj.patel[at]atlasvc.com` | Repaired to `raj.patel@atlasvc.com` | `EMAIL_REPAIRED` (warning) |
| CAL-A20 | attendee | `"external-guests"` | Not an email. Kept as a label and excluded from people matching. | `EMAIL_INVALID` (warning) |
| CRM-1017 | `client_name` | `"Multiple"` | A placeholder, not a person. Treated as unknown client; the reason says the CRM value is a placeholder. | `PLACEHOLDER_VALUE` (warning) |
| CRM-1010 | `notes` | `""` | Normalized to empty. Shown as "—". | `MISSING_FIELD` (info) |
| CRM-1006/1009/1013/1019 | `client_name`/`client_company` | `null` | Expected for `meeting_type: Internal`. **Not** an issue. | none |
| CRM-1003/1007/1014/1018 | `location` | `null` | Expected for `Virtual` meetings. **Not** an issue. Where the calendar has a place, the reason reads "not applicable: CRM records a virtual meeting (no location)". | none |

### 2.2 Duplicate within one source

| Records | Evidence | Handling |
|---|---|---|
| **CAL-A5** "Investor Update - Pinnacle" 11:00–12:00 and **CAL-A6** "Pinnacle Group - Q1 Update" 11:30–12:30, both 2025-03-17 | Same date, overlapping times, same organizer, shared external attendee `kevin.obrien@pinnaclegp.com`. A6 was created 8 days later and adds Sandra Mills (CIO). The CRM note on 1005 says "Kevin may bring CIO". | Grouped as possible duplicates (same date, starts 30 min apart, shared external participant). **A6 (newer) is primary** and matches CRM-1005 (0.85). A5 is attached as `superseded`, visible in the detail view, and flagged `POSSIBLE_DUPLICATE`. *Alternative policy:* treat both as separate meetings. We don't, because overlapping meetings with the same client and owner are far more likely to be a reschedule. |
| **CAL-A3** and **CAL-A18** "Weekly Team Sync" | Same title and attendees, but **different dates** (03-11, 03-18) and `is_recurring: true` | **Not duplicates.** They are two occurrences of one recurring meeting. The dedupe rule requires the same date, so they stay separate. |

No duplicates exist within the CRM. Same-client pairs there (1004/1018 Crestview, 1008/1015 Atlas, 1010/1020
Northwind, 1001/1007 Meridian) are on different dates and are genuine follow-ups.

### 2.3 Cross-source conflicts (→ `conflicts[]`)

| Meeting | Field | CRM | Calendar | Shown value | Severity |
|---|---|---|---|---|---|
| CRM-1002 / CAL-A2 Summit Advisors | mode (also explains location: `related_fields`) | In-Person, "NYC Office - 30th Floor" | Zoom (link) | Calendar: virtual, "Zoom - https://zoom.us/j/…" | **high** (one conflict) |
| CRM-1004 / CAL-A4 Crestview DD | start time | 14:00 | 19:00Z = **15:00 EDT** | Calendar 15:00 | **high** (60 min) |
| CRM-1005 / CAL-A6 Pinnacle | start time | 11:00 | 11:30 | Calendar 11:30 (Calendar created more recently, shown as a hint) | **high** (30 min) |
| CRM-1009 / CAL-A10 Board Prep | status | Cancelled | confirmed | **Cancelled** (cancelled-wins rule) | **high** |
| CRM-1016 / CAL-A17 ESG | start time | 13:00 | 15:00 | Calendar 15:00 (Calendar created more recently, shown as a hint) | **high** (120 min) |
| CRM-1017 / CAL-A20 Closing Dinner | location | "The Palm - DC" | "The Palm Restaurant" | Calendar "The Palm Restaurant" | low (wording overlaps) |

**About CRM-1004:** US daylight saving began on 2025-03-09, so 19:00 UTC on 2025-03-13 is 15:00 in New York, not
14:00. The records only agree if someone converted with EST (UTC−5) by mistake. We don't "fix" the CRM value to agree.
We show the one-hour difference and explain it. This depends on the documented assumption that times without a zone are in
`America/New_York`.

### 2.4 Differences that are **not** conflicts (graded `agree` or `compatible`)

| Meeting | Field | CRM | Calendar | Status and reason |
|---|---|---|---|---|
| 1001/A1 | location | HQ - Conference Room B | Conference Room B | `compatible`: one is more specific |
| 1011/A12 | location | NYC Office | NYC Office - 12th Floor | `compatible`: one is more specific |
| 1015/A16 | location | HQ - Conference Room A | Conference Room A | `compatible`: one is more specific |
| 1012/A13 | location | Zoom | Zoom - https://zoom.us/j/11223344 | `compatible`: one is more specific |
| 1005/A6 | location | Boston Office | Boston Office | `agree`: same location (A5 had "Room 301") |
| 1012/A13, 1007/A8, 1018/A21 | mode | Virtual | Zoom (± link) | `agree`: both virtual |
| 1001/A1, 1007/A8 | status | Completed / Scheduled | confirmed | `compatible`: same canonical status, different words |
| 1002/A2 and most others | status | Confirmed | confirmed | `agree`: both confirmed |
| 1013/A14 | owner vs organizer | Sarah Chen | priya.sharma (organizer) | `compatible`: different roles; sarah.chen attends |
| all matched | title, notes | e.g. "Annual Allocation Review" | "Horizon Wealth - Year-End Review" | `compatible`: free-text wording differs; both shown |

### 2.5 Noted but deliberately not acted on

- **CRM-1009 notes:** "CANCELLED — rescheduled to 3/26". Neither source has a 3/26 Board Prep record. The service
  does **not** parse free-text notes or invent meetings. The note is shown as-is.
- **`created_at` as recency:** used only as a hint on conflicts. It is a creation time, not a last-modified time, so it
  can't prove which source is current (e.g. CAL-A2 is *older* than CRM-1002).
- **Recurring events** (CAL-A3, A7, A18) are not expanded into future occurrences. Each record is one occurrence.

## 3. Expected reconciliation (golden test)

**24 unified meetings** = 17 matched + 3 CRM-only + 4 Calendar-only, plus 1 superseded duplicate (CAL-A5) attached
to a matched meeting. All 42 input records can be found in the output.

| # | Date | CRM | Calendar | Result | Conflicts | Issues |
|---|---|---|---|---|---|---|
| 1 | 03-10 | 1001 | A1 | matched | — | — |
| 2 | 03-11 | — | A3 | calendar_only (recurring) | — | — |
| 3 | 03-12 | 1002 | A2 | matched | mode (high; also explains location) | — |
| 4 | 03-13 | 1004 | A4 | matched | time 60 min (high) | TIMEZONE_EXPLICIT |
| 5 | 03-14 | 1003 | — | crm_only | — | — |
| 6 | 03-14 | 1006 | A7 | matched | — | — |
| 7 | 03-14 | — | A11 | calendar_only | — | MISSING_FIELD ×3, FORMAT_INCONSISTENT |
| 8 | 03-15 | 1008 | A9 | matched | — | DATE_REPAIRED |
| 9 | 03-17 | 1005 | A6 (+A5 superseded) | matched | time 30 min (high) | POSSIBLE_DUPLICATE |
| 10 | 03-18 | — | A18 | calendar_only (recurring) | — | — |
| 11 | 03-18 | 1007 | A8 | matched | — | MISSING_FIELD (CRM time) |
| 12 | 03-19 | 1009 | A10 | matched | status (high) | — |
| 13 | 03-20 | 1010 | — | crm_only | — | MISSING_FIELD (notes, info) |
| 14 | 03-21 | 1011 | A12 | matched | — | — |
| 15 | 03-21 | 1012 | A13 | matched | — | — |
| 16 | 03-24 | 1013 | A14 | matched | — | — |
| 17 | 03-25 | 1014 | A15 | matched | — | MISSING_FIELD (cal location, info) |
| 18 | 03-25 | 1018 | A21 | matched | — | — |
| 19 | 03-26 | 1015 | A16 | matched | — | EMAIL_REPAIRED |
| 20 | 03-27 | 1016 | A17 | matched | time 120 min (high) | — |
| 21 | 03-28 | — | A19 | calendar_only | — | — |
| 22 | 03-28 | 1017 | A20 | matched | location (low) | PLACEHOLDER_VALUE, EMAIL_INVALID |
| 23 | 04-01 | 1019 | A22 | matched | — | — |
| 24 | 04-02 | 1020 | — | crm_only | — | — |

Totals: **5 high-severity conflicts** (1002, 1004, 1005, 1009, 1016) and **1 low-severity conflict** (1017).

### Hardest pairs for the matcher (useful when tuning)

- **3/14:** CRM-1003 (Rachel Torres, 15:00) must **not** match CAL-A11 (Client Reception, 18:00). No shared people, no
  shared title words, 3 hours apart: the pair scores 0.03.
- **3/18:** CRM-1007 (no time) is up against CAL-A8 and CAL-A18 (Weekly Sync, 09:00). It is decided by `david.park` and
  the Meridian domain: A8 scores 0.8017, A18 0.2225.
- **3/24:** CRM-1013 vs CAL-A14 matches at 0.6375, the lowest accepted score. It rests on people (owner attends),
  company (both internal), time and location. The titles share only "prep", because "LPAC" is not expanded to
  "LP Advisory Committee" (nested acronyms are not modelled).
- **3/27:** CRM-1016 vs CAL-A17. The 2-hour difference lowers the time score, so people and company (`karen.white`,
  `redwoodinst.com`) have to carry the match: 0.8167.
- **3/28:** CRM-1017 has no usable client name. It matches CAL-A20 (0.795) on title ("Closing Dinner"), exact time, and
  location ("The Palm"), not CAL-A19 (Roadshow Prep, 14:00). A19 scores 0.385, the highest rejected candidate.
- **4/01:** CRM-1019 "Quarterly Business Review" vs CAL-A22 "QBR - Q1 Wrap" share no literal title words. They match
  (0.825) because the acronym `QBR` is expanded to the CRM title's initials.
