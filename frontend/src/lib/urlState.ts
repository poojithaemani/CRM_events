// The view (filters, selected meeting, report panel) lives in the query string, so any view can be shared,
// bookmarked or reloaded.
import type { ListParams, MeetingStatus } from "../api/types";

export type SourceFilter = "crm" | "calendar" | "both";

export interface Filters {
  source: SourceFilter | "";
  conflictsOnly: boolean;
  issuesOnly: boolean;
  status: MeetingStatus | "";
  q: string;
}

export interface ViewState {
  filters: Filters;
  meetingId: string | null;
  showReport: boolean;
}

export const EMPTY_FILTERS: Filters = { source: "", conflictsOnly: false, issuesOnly: false, status: "", q: "" };

const SOURCES: readonly string[] = ["crm", "calendar", "both"];
const STATUSES: readonly string[] = ["confirmed", "tentative", "cancelled", "unknown"];

export function readViewState(search: string): ViewState {
  const params = new URLSearchParams(search);
  const source = params.get("source") ?? "";
  const status = params.get("status") ?? "";
  return {
    filters: {
      source: SOURCES.includes(source) ? (source as SourceFilter) : "",
      conflictsOnly: params.get("has_conflicts") === "true",
      issuesOnly: params.get("has_issues") === "true",
      status: STATUSES.includes(status) ? (status as MeetingStatus) : "",
      q: params.get("q") ?? "",
    },
    meetingId: params.get("meeting"),
    showReport: params.get("report") === "1",
  };
}

export function toSearch(view: ViewState): string {
  const params = new URLSearchParams();
  const { filters } = view;
  if (filters.source) params.set("source", filters.source);
  if (filters.conflictsOnly) params.set("has_conflicts", "true");
  if (filters.issuesOnly) params.set("has_issues", "true");
  if (filters.status) params.set("status", filters.status);
  if (filters.q.trim()) params.set("q", filters.q.trim());
  if (view.meetingId) params.set("meeting", view.meetingId);
  if (view.showReport) params.set("report", "1");
  const text = params.toString();
  return text ? `?${text}` : "";
}

/** Filters as API query parameters. */
export function toListParams(filters: Filters): ListParams {
  return {
    source: filters.source || undefined,
    has_conflicts: filters.conflictsOnly || undefined,
    has_issues: filters.issuesOnly || undefined,
    status: filters.status || undefined,
    q: filters.q.trim() || undefined,
  };
}

export function hasActiveFilters(filters: Filters): boolean {
  return toSearch({ filters, meetingId: null, showReport: false }) !== "";
}
