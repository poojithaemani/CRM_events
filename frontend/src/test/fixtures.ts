// Hand-built API payloads, typed against the generated schema so a backend change breaks compilation here.
import type { FieldValue, Health, MeetingList, SyncReport, UnifiedMeeting } from "../api/types";

function field(
  value: FieldValue["value"],
  crm: FieldValue["value"],
  calendar: FieldValue["value"],
  status: FieldValue["status"],
  reason: string,
  source: FieldValue["source"] = value === null ? null : "calendar",
): FieldValue {
  return { value, source, values: { crm, calendar }, status, reason };
}

/** Modelled on CRM-1002 / CAL-A2: in person in the CRM, Zoom in the calendar. */
export const meetingWithModeConflict: UnifiedMeeting = {
  id: "mtg_mode",
  match_status: "matched",
  confidence: 0.775,
  match_reasons: [
    "client mark.johnson is an attendee",
    "company word 'summit' in attendee domain summitadv.com",
    "titles share: portfolio",
    "same start time",
    "in person vs virtual",
  ],
  score_breakdown: { people: 1, company: 1, title: 0.5, time: 1, location: 0 },
  date: "2025-03-12",
  start: "2025-03-12T10:00:00-04:00",
  end: "2025-03-12T11:00:00-04:00",
  title: "Portfolio Walkthrough",
  status: "confirmed",
  fields: {
    title: field("Portfolio Walkthrough", "Portfolio Walkthrough", "Summit Advisors - Portfolio Discussion",
      "compatible", "free-text wording differs; both shown", "crm"),
    start: field("2025-03-12T10:00:00-04:00", "2025-03-12T10:00:00-04:00", "2025-03-12T10:00:00-04:00", "agree",
      "same start time"),
    end: field("2025-03-12T11:00:00-04:00", null, "2025-03-12T11:00:00-04:00", "single_source",
      "only the calendar records the end time"),
    client_name: field("Mark Johnson", "Mark Johnson", null, "single_source", "only the CRM records the client", "crm"),
    client_company: field("Summit Advisors", "Summit Advisors", null, "single_source",
      "only the CRM records the client's company", "crm"),
    owner: field("Sarah Chen", "Sarah Chen", "sarah.chen@firma.com", "agree",
      "the relationship owner organized the meeting", "crm"),
    mode: field("virtual", "in_person", "virtual", "conflict", "in person vs virtual"),
    location: field("Zoom - https://zoom.us/j/1", "NYC Office - 30th Floor", "Zoom - https://zoom.us/j/1", "conflict",
      "follows from the in person vs virtual conflict"),
    meeting_link: field("https://zoom.us/j/1", null, "https://zoom.us/j/1", "missing",
      "not applicable: CRM records an in-person meeting (no link)"),
    attendees: field(["sarah.chen@firma.com", "mark.johnson@summitadv.com"], null,
      ["sarah.chen@firma.com", "mark.johnson@summitadv.com"], "single_source", "only the calendar records attendees"),
    status: field("confirmed", "Confirmed", "confirmed", "agree", "both confirmed", "crm"),
    notes: field("Walk through positioning.", "Walk through positioning.", "Portfolio walkthrough.", "compatible",
      "free-text wording differs; both shown", "crm"),
    is_recurring: field(false, null, false, "single_source", "only the calendar records recurrence"),
  },
  conflicts: [
    {
      field: "mode",
      related_fields: ["location"],
      severity: "high",
      crm: "in person (NYC Office - 30th Floor)",
      calendar: "virtual (Zoom - https://zoom.us/j/1)",
      shown: "virtual",
      newer_source: "crm",
      message: "CRM says in person (NYC Office - 30th Floor), calendar says virtual (Zoom - https://zoom.us/j/1)",
    },
  ],
  issues: [
    {
      code: "MISSING_FIELD",
      severity: "info",
      source: "calendar",
      source_id: "CAL-X2",
      field: "description",
      message: "description is missing or empty",
    },
  ],
  sources: [
    { system: "crm", id: "CRM-X2", created_at: "2025-03-01T11:30:00Z", raw: { crm_id: "CRM-X2" } },
    { system: "calendar", id: "CAL-X2", created_at: "2025-02-28T15:45:00Z", raw: { event_id: "CAL-X2" } },
  ],
  duplicates: [],
};

export const meetingList: MeetingList = {
  total: 2,
  items: [
    {
      id: "mtg_mode",
      match_status: "matched",
      date: "2025-03-12",
      start: "2025-03-12T10:00:00-04:00",
      end: "2025-03-12T11:00:00-04:00",
      title: "Portfolio Walkthrough",
      status: "confirmed",
      client_name: "Mark Johnson",
      client_company: "Summit Advisors",
      owner: "Sarah Chen",
      mode: "virtual",
      location: "Zoom - https://zoom.us/j/1",
      confidence: 0.775,
      conflict_count: 1,
      max_severity: "high",
      issue_count: 1,
      duplicate_count: 0,
      sources: [
        { system: "crm", id: "CRM-X2" },
        { system: "calendar", id: "CAL-X2" },
      ],
    },
    {
      id: "mtg_crm",
      match_status: "crm_only",
      date: "2025-03-14",
      start: "2025-03-14T15:00:00-04:00",
      end: null,
      title: "Introductory Call",
      status: "cancelled",
      client_name: null,
      client_company: null,
      owner: "James Wu",
      mode: "virtual",
      location: null,
      confidence: null,
      conflict_count: 0,
      max_severity: null,
      issue_count: 0,
      duplicate_count: 0,
      sources: [{ system: "crm", id: "CRM-X3" }],
    },
  ],
};

export const syncReport: SyncReport = {
  generated_at: "2025-04-01T12:00:00Z",
  counts: {
    crm_records: 2, calendar_records: 1, meetings: 2, matched: 1, crm_only: 1, calendar_only: 0, superseded: 0,
    conflicts_high: 1, conflicts_low: 0, issues: 1,
  },
  unmatched_crm: ["CRM-X3"],
  unmatched_calendar: [],
  duplicate_groups: [],
  issue_counts: { MISSING_FIELD: 1 },
  settings: { business_tz: "America/New_York", match_threshold: 0.55 },
  assumptions: ["Times without a time zone are read as America/New_York wall time."],
};

export const healthy: Health = { status: "ok", meetings: 2, last_sync_at: "2025-04-01T12:00:00Z", last_error: null };

/** A CRM-only meeting: nothing in the calendar scored above the match threshold. */
export const crmOnlyMeeting: UnifiedMeeting = {
  ...meetingWithModeConflict,
  id: "mtg_crm",
  match_status: "crm_only",
  confidence: null,
  match_reasons: [],
  score_breakdown: null,
  title: "Introductory Call",
  status: "cancelled",
  conflicts: [],
  issues: [],
  sources: [{ system: "crm", id: "CRM-X3", created_at: "2025-03-01T09:00:00Z", raw: { crm_id: "CRM-X3" } }],
};
