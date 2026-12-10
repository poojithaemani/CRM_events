// Pure formatting helpers. Times are shown in the business time zone reported by the backend.
import type { FieldName, FieldScalar, MeetingStatus } from "../api/types";
import { STATUS_LABEL } from "./labels";

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;
const HTTP_URL = /^https?:\/\//i;
export const EMPTY = "—";

/** The browser's own zone, used until the backend's business time zone is known. */
export function browserTimeZone(): string {
  return Intl.DateTimeFormat().resolvedOptions().timeZone;
}

/** A calendar date ("YYYY-MM-DD") formatted without shifting it through any time zone. */
export function formatDateOnly(date: string, style: "medium" | "heading" = "medium"): string {
  const utcMidnight = new Date(`${date}T00:00:00Z`);
  if (style === "heading") {
    // e.g. "Mon 10 Mar 2025"
    return new Intl.DateTimeFormat("en-GB", {
      timeZone: "UTC",
      weekday: "short",
      day: "numeric",
      month: "short",
      year: "numeric",
    })
      .format(utcMidnight)
      .replace(",", "");
  }
  return new Intl.DateTimeFormat("en-US", { timeZone: "UTC", dateStyle: "medium" }).format(utcMidnight);
}

/** e.g. "Mar 13, 2025, 3:00 PM EDT"; a bare date reads "Mar 18, 2025 (time unknown)". */
export function formatDateTime(iso: string, tz: string): string {
  if (DATE_ONLY.test(iso)) return `${formatDateOnly(iso)} (time unknown)`;
  // Component options rather than dateStyle/timeStyle: those can't be combined with timeZoneName.
  return new Intl.DateTimeFormat("en-US", {
    timeZone: tz,
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  }).format(new Date(iso));
}

/** e.g. "3:00 PM" */
export function formatTime(iso: string, tz: string): string {
  return new Intl.DateTimeFormat("en-US", { timeZone: tz, timeStyle: "short" }).format(new Date(iso));
}

export function modeLabel(mode: string | null | undefined): string {
  if (mode === "in_person") return "In person";
  if (mode === "virtual") return "Virtual";
  return "Unknown";
}

export function statusLabel(status: string): string {
  return STATUS_LABEL[status as MeetingStatus] ?? status.charAt(0).toUpperCase() + status.slice(1);
}

/** Only http(s) URLs may become links; anything else (e.g. "javascript:") is shown as text. */
export function isHttpUrl(value: string): boolean {
  return HTTP_URL.test(value.trim());
}

export function formatPercent(fraction: number): string {
  return `${Math.round(fraction * 100)}%`;
}

/** A field value as display text (a list for attendees). Empty values read "—". */
export function formatFieldValue(field: FieldName, value: FieldScalar, tz: string): string | string[] {
  if (value === null || value === "" || (Array.isArray(value) && value.length === 0)) return EMPTY;
  if (Array.isArray(value)) return value;
  if (typeof value === "boolean") return value ? "Yes" : "No";
  switch (field) {
    case "start":
    case "end":
      return formatDateTime(value, tz);
    case "mode":
      return modeLabel(value);
    case "status":
      return statusLabel(value);
    default:
      return value;
  }
}
