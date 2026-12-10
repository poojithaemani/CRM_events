import { useCallback, useEffect, useRef, useState } from "react";
import { ApiError, getHealth, getSyncReport, listMeetings, runSync } from "./api/client";
import { FilterBar } from "./components/FilterBar";
import { HealthBanner } from "./components/HealthBanner";
import { MeetingDetail } from "./components/MeetingDetail";
import { MeetingList } from "./components/MeetingList";
import { StatusMessage } from "./components/StatusMessage";
import { SyncReportPanel } from "./components/SyncReportPanel";
import { Toolbar } from "./components/Toolbar";
import { useApi } from "./hooks/useApi";
import { browserTimeZone, formatTime } from "./lib/format";
import { EMPTY_FILTERS, type Filters, readViewState, toListParams, toSearch, type ViewState } from "./lib/urlState";

export function App() {
  const [view, setView] = useState<ViewState>(() => readViewState(window.location.search));
  // Bumped after every sync attempt so all panels refetch.
  const [refreshToken, setRefreshToken] = useState(0);
  const [syncing, setSyncing] = useState(false);
  const [syncMessage, setSyncMessage] = useState("");

  const health = useApi(getHealth, [refreshToken]);
  const report = useApi(getSyncReport, [refreshToken]);
  const listParams = toListParams(view.filters);
  const list = useApi((signal) => listMeetings(listParams, signal), [JSON.stringify(listParams), refreshToken]);

  // Until the report names the business time zone, times fall back to the browser's (the header stays quiet).
  const businessTimeZone = stringSetting(report.data?.settings.business_tz);
  const timeZone = businessTimeZone ?? browserTimeZone();
  const threshold = numberSetting(report.data?.settings.match_threshold);

  // Selecting a meeting adds a history entry (Back returns to the previous one); filter changes replace it.
  const navigate = useCallback((next: ViewState, mode: "push" | "replace") => {
    setView(next);
    const url = `${window.location.pathname}${toSearch(next)}`;
    if (mode === "push") window.history.pushState(null, "", url);
    else window.history.replaceState(null, "", url);
  }, []);

  // Each pane scrolls on its own; a newly opened meeting or report starts at the top.
  const detailPane = useRef<HTMLElement>(null);
  useEffect(() => {
    if (detailPane.current) detailPane.current.scrollTop = 0;
  }, [view.meetingId, view.showReport]);

  useEffect(() => {
    const restore = () => setView(readViewState(window.location.search));
    window.addEventListener("popstate", restore);
    return () => window.removeEventListener("popstate", restore);
  }, []);

  const setFilters = useCallback(
    (filters: Filters) => navigate({ ...view, filters }, "replace"),
    [navigate, view],
  );
  const selectMeeting = (id: string) => navigate({ ...view, meetingId: id, showReport: false }, "push");
  const toggleReport = () => navigate({ ...view, showReport: !view.showReport }, "replace");
  const pickId = (id: string) => navigate({ ...view, filters: { ...EMPTY_FILTERS, q: id } }, "replace");

  async function sync() {
    setSyncing(true);
    setSyncMessage("");
    try {
      const result = await runSync();
      setSyncMessage(`Synced at ${formatTime(result.generated_at, timeZone)} — ${result.counts.meetings} meetings`);
    } catch (error) {
      setSyncMessage(error instanceof Error ? error.message : String(error));
    } finally {
      setSyncing(false);
      setRefreshToken((n) => n + 1);
    }
  }

  const listUnavailable = list.error instanceof ApiError && list.error.status === 503;
  const healthProblem = health.data?.status === "degraded" ? (health.data.last_error ?? "no data yet") : undefined;
  const problem = healthProblem ?? (listUnavailable ? list.error?.message : undefined);

  return (
    <>
      <Toolbar
        timeZone={businessTimeZone}
        showReport={view.showReport}
        onToggleReport={toggleReport}
        onSync={sync}
        syncing={syncing}
        syncMessage={syncMessage}
      />
      {problem && (
        <HealthBanner problem={problem} hasData={(health.data?.meetings ?? 0) > 0} onRetry={sync} syncing={syncing} />
      )}
      <main className="layout">
        <nav aria-label="Meetings" className="list-pane">
          <FilterBar filters={view.filters} onChange={setFilters} total={list.data?.total} />
          {list.data ? (
            list.data.items.length > 0 ? (
              <MeetingList
                meetings={list.data.items}
                selectedId={view.meetingId}
                onSelect={selectMeeting}
                timeZone={timeZone}
              />
            ) : (
              <StatusMessage kind="empty" action={{ label: "Clear filters", onClick: () => setFilters(EMPTY_FILTERS) }}>
                No meetings match these filters.
              </StatusMessage>
            )
          ) : list.error ? (
            <StatusMessage kind="error" action={{ label: "Retry", onClick: list.reload }}>
              {listUnavailable ? `Data sync problem: ${list.error.message}` : `Could not load meetings: ${list.error.message}`}
            </StatusMessage>
          ) : (
            <StatusMessage kind="loading">Loading meetings…</StatusMessage>
          )}
        </nav>
        <section ref={detailPane} className="detail-pane" aria-label={view.showReport ? "Sync report" : "Meeting detail"}>
          {view.showReport ? (
            report.data ? (
              <SyncReportPanel report={report.data} timeZone={timeZone} onPickId={pickId} />
            ) : report.error ? (
              <StatusMessage kind="error" action={{ label: "Retry", onClick: report.reload }}>
                Could not load the sync report: {report.error.message}
              </StatusMessage>
            ) : (
              <StatusMessage kind="loading">Loading the sync report…</StatusMessage>
            )
          ) : view.meetingId ? (
            <MeetingDetail
              meetingId={view.meetingId}
              timeZone={timeZone}
              threshold={threshold}
              refreshToken={refreshToken}
            />
          ) : (
            <p className="muted placeholder">Select a meeting to see where each value came from.</p>
          )}
        </section>
      </main>
    </>
  );
}

function stringSetting(value: unknown): string | undefined {
  return typeof value === "string" ? value : undefined;
}

function numberSetting(value: unknown): number | undefined {
  return typeof value === "number" ? value : undefined;
}
