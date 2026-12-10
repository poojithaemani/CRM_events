// Display labels and constants shared by the components.
import type { FieldName, FieldStatus, MatchStatus, MeetingStatus, Severity, SignalName, Source } from "../api/types";

export const SOURCE_LABEL: Record<Source, string> = { crm: "CRM", calendar: "Calendar" };

/** A source inside a sentence, e.g. "Only in the calendar". */
export const SOURCE_NOUN: Record<Source, string> = { crm: "the CRM", calendar: "the calendar" };

/** Badge text for where a meeting came from. */
export const MATCH_LABEL: Record<MatchStatus, string> = {
  matched: "Both",
  crm_only: "CRM",
  calendar_only: "Calendar",
};

export const MATCH_DESCRIPTION: Record<MatchStatus, string> = {
  matched: "Matched across both sources",
  crm_only: "Only in the CRM",
  calendar_only: "Only in the calendar",
};

export const FIELD_STATUS_LABEL: Record<FieldStatus, string> = {
  agree: "agree",
  compatible: "compatible",
  conflict: "conflict",
  missing: "missing",
  single_source: "single source",
};

export const SEVERITY_LABEL: Record<Severity, string> = { high: "HIGH", low: "LOW" };

export const STATUS_LABEL: Record<MeetingStatus, string> = {
  confirmed: "Confirmed",
  tentative: "Tentative",
  cancelled: "Cancelled",
  unknown: "Unknown",
};

/** Rows of the field comparison table, in display order. */
export const FIELD_ROWS: ReadonlyArray<{ field: FieldName; label: string }> = [
  { field: "title", label: "Title" },
  { field: "start", label: "Start" },
  { field: "end", label: "End" },
  { field: "status", label: "Status" },
  { field: "mode", label: "Mode" },
  { field: "location", label: "Location" },
  { field: "meeting_link", label: "Meeting link" },
  { field: "client_name", label: "Client" },
  { field: "client_company", label: "Company" },
  { field: "owner", label: "Owner / organizer" },
  { field: "attendees", label: "Attendees" },
  { field: "notes", label: "Notes" },
  { field: "is_recurring", label: "Recurring" },
];

const FIELD_LABELS = new Map<string, string>(FIELD_ROWS.map(({ field, label }) => [field, label]));

/** Display name of a field, e.g. "meeting_link" -> "Meeting link"; unknown names are shown as they are. */
export function fieldLabel(field: string): string {
  return FIELD_LABELS.get(field) ?? field;
}

/**
 * Match signal weights. They mirror MATCH_WEIGHTS in backend/app/reconcile/matcher.py (the API exposes only each
 * signal's score); keep the two in step.
 */
export const SIGNALS: ReadonlyArray<{ name: SignalName; label: string; weight: number }> = [
  { name: "people", label: "People", weight: 0.35 },
  { name: "company", label: "Company", weight: 0.15 },
  { name: "title", label: "Title", weight: 0.25 },
  { name: "time", label: "Time", weight: 0.15 },
  { name: "location", label: "Location", weight: 0.1 },
];
