// Thin fetch wrappers for the backend API. URLs are relative: the Vite dev server proxies /api to the backend,
// and in production the backend serves this app, so the browser only ever talks to one origin.
import type { Health, ListParams, MeetingList, SyncReport, UnifiedMeeting } from "./types";

/** A non-2xx response, with the backend's explanation in `detail`. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly detail: string,
  ) {
    super(detail);
    this.name = "ApiError";
  }

  /**
   * Build an error from a response body. FastAPI sends `{"detail": "text"}` for 404/503 and
   * `{"detail": [{"msg": ...}, ...]}` for validation errors (422).
   */
  static fromBody(status: number, statusText: string, body: unknown): ApiError {
    const detail = isRecord(body) ? body.detail : undefined;
    if (typeof detail === "string") return new ApiError(status, detail);
    if (Array.isArray(detail)) {
      const messages = detail.map((item) => (isRecord(item) && typeof item.msg === "string" ? item.msg : null));
      const text = messages.filter((m): m is string => m !== null).join("; ");
      if (text) return new ApiError(status, text);
    }
    return new ApiError(status, statusText || `HTTP ${status}`);
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null;
}

/** Query string for the list endpoint: empty values are left out, and boolean flags are only sent when true. */
export function buildQuery(params: ListParams): string {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "" || value === false) continue;
    query.set(key, String(value));
  }
  const text = query.toString();
  return text ? `?${text}` : "";
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const response = await fetch(path, { ...init, headers: { Accept: "application/json" } });
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => undefined);
    throw ApiError.fromBody(response.status, response.statusText, body);
  }
  return (await response.json()) as T;
}

export const getHealth = (signal?: AbortSignal) => request<Health>("/api/health", { signal });

export const listMeetings = (params: ListParams, signal?: AbortSignal) =>
  request<MeetingList>(`/api/meetings${buildQuery(params)}`, { signal });

export const getMeeting = (id: string, signal?: AbortSignal) =>
  request<UnifiedMeeting>(`/api/meetings/${encodeURIComponent(id)}`, { signal });

export const getSyncReport = (signal?: AbortSignal) => request<SyncReport>("/api/sync-report", { signal });

export const runSync = () => request<SyncReport>("/api/sync", { method: "POST" });
