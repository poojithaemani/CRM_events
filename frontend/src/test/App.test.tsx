import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { App } from "../App";
import { crmOnlyMeeting, healthy, meetingList, meetingWithModeConflict, syncReport } from "./fixtures";

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function mockApi(overrides: Record<string, () => Response> = {}) {
  const routes: Record<string, () => Response> = {
    "/api/health": () => json(healthy),
    "/api/sync-report": () => json(syncReport),
    "/api/meetings": () => json(meetingList),
    "/api/meetings/mtg_mode": () => json(meetingWithModeConflict),
    "/api/meetings/mtg_crm": () => json(crmOnlyMeeting),
    ...overrides,
  };
  const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
    const path = new URL(String(input), "http://localhost").pathname;
    const route = routes[path];
    return route ? route() : json({ detail: "not found" }, 404);
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

beforeEach(() => window.history.replaceState(null, "", "/"));
afterEach(() => vi.unstubAllGlobals());

describe("App", () => {
  it("lists meetings with source badges", async () => {
    mockApi();
    render(<App />);
    const nav = await screen.findByRole("navigation", { name: "Meetings" });
    await within(nav).findByText("Portfolio Walkthrough");
    expect(within(nav).getByText("Both")).toBeTruthy();
    expect(within(nav).getByText("CRM")).toBeTruthy();
    expect(within(nav).getByText("1 conflict (high)")).toBeTruthy();
    const cancelled = within(nav).getByRole("button", { name: /Introductory Call/ });
    expect(within(cancelled).getByText("Cancelled")).toBeTruthy();
    expect(within(nav).getByText("2 meetings")).toBeTruthy();
    expect(screen.getByText("Times shown in America/New_York")).toBeTruthy();
  });

  it("opens a meeting with its conflicts and issues", async () => {
    mockApi();
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /Portfolio Walkthrough/ }));
    expect(await screen.findByText("Data quality issues")).toBeTruthy();
    expect(screen.getByText("Conflicts between sources")).toBeTruthy();
    expect(screen.getByText("(also affects: Location)")).toBeTruthy();
    expect(screen.getByText("CRM record was created more recently (hint only)")).toBeTruthy();
    expect(window.location.search).toBe("?meeting=mtg_mode");
  });

  it("links the summary chips to their sections", async () => {
    mockApi();
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /Portfolio Walkthrough/ }));
    const conflicts = await screen.findByRole("link", { name: "1 conflict" });
    expect(conflicts.getAttribute("href")).toBe("#conflicts");
    expect(screen.getByRole("link", { name: "1 issue" }).getAttribute("href")).toBe("#issues");
    expect(document.getElementById("conflicts")?.textContent).toContain("Conflicts between sources");
    expect(document.getElementById("issues")?.textContent).toContain("Data quality issues");
  });

  it("scrolls a deep-linked meeting into view in the list", async () => {
    const scroll = vi.spyOn(Element.prototype, "scrollIntoView");
    window.history.replaceState(null, "", "/?meeting=mtg_crm");
    mockApi();
    render(<App />);
    const row = await screen.findByRole("button", { name: /Introductory Call/ });
    await waitFor(() => expect(scroll).toHaveBeenCalledWith({ block: "nearest" }));
    expect(scroll.mock.contexts).toContain(row);
    expect(row.getAttribute("aria-current")).toBe("true");
    scroll.mockRestore();
  });

  it("explains a single-source meeting under a plain heading", async () => {
    mockApi();
    render(<App />);
    fireEvent.click(await screen.findByRole("button", { name: /Introductory Call/ }));
    expect(await screen.findByRole("heading", { name: "Matching" })).toBeTruthy();
    expect(screen.getByText(/^Only in the CRM; no record in the other system/)).toBeTruthy();
    expect(screen.getByText(/· Only in the CRM$/)).toBeTruthy();
  });

  it("explains when the backend has no data", async () => {
    mockApi({
      "/api/health": () => json({ status: "degraded", meetings: 0, last_sync_at: null, last_error: null }),
      "/api/meetings": () => json({ detail: "No successful sync yet: AdapterError: crm_events.json: file not found" }, 503),
      "/api/sync-report": () => json({ detail: "No successful sync yet" }, 503),
    });
    render(<App />);
    await waitFor(() => expect(screen.getAllByText(/Data sync problem/).length).toBeGreaterThan(0));
    expect(screen.getByRole("button", { name: "Retry sync" })).toBeTruthy();
    expect(screen.queryByText(/Times shown in/)).toBeNull(); // no report yet, so no business time zone to name
  });
});
