import { ApiError, getMeeting } from "../api/client";
import { useApi } from "../hooks/useApi";
import { formatDateOnly, formatDateTime } from "../lib/format";
import { MATCH_DESCRIPTION, STATUS_LABEL } from "../lib/labels";
import { SourceBadge } from "./Badges";
import { ConflictList } from "./ConflictList";
import { DuplicateList } from "./DuplicateList";
import { FieldTable } from "./FieldTable";
import { IssueList } from "./IssueList";
import { MatchExplanation } from "./MatchExplanation";
import { RawRecords } from "./RawRecords";
import { StatusMessage } from "./StatusMessage";

interface Props {
  meetingId: string;
  timeZone: string;
  threshold: number | undefined;
  /** Bumped after each sync; a non-zero value means the data has been re-synced since the page loaded. */
  refreshToken: number;
}

export function MeetingDetail({ meetingId, timeZone, threshold, refreshToken }: Props) {
  const { data: meeting, error, loading, reload } = useApi(
    (signal) => getMeeting(meetingId, signal),
    [meetingId, refreshToken],
  );

  if (error) {
    if (error instanceof ApiError && error.status === 404) {
      return (
        <StatusMessage kind="empty">
          {refreshToken > 0 ? "This meeting no longer exists after the re-sync." : "Meeting not found."}
        </StatusMessage>
      );
    }
    return (
      <StatusMessage kind="error" action={{ label: "Retry", onClick: reload }}>
        Could not load the meeting: {error.message}
      </StatusMessage>
    );
  }
  if (!meeting) return loading ? <StatusMessage kind="loading">Loading meeting…</StatusMessage> : null;

  const when = meeting.start
    ? formatDateTime(meeting.start, timeZone)
    : meeting.date
      ? `${formatDateOnly(meeting.date)} (time unknown)`
      : "Date unknown";

  return (
    <article className="meeting-detail" aria-labelledby="detail-title">
      <header>
        <h2 id="detail-title" className={meeting.status === "cancelled" ? "cancelled" : undefined}>
          {meeting.title ?? "(untitled)"}
        </h2>
        <p>
          {when} · {STATUS_LABEL[meeting.status]} · {MATCH_DESCRIPTION[meeting.match_status]}
        </p>
        <p className="source-list">
          {meeting.sources.map((source) => (
            <SourceBadge key={`${source.system}-${source.id}`} source={source.system} id={source.id} />
          ))}
        </p>
        <p>
          <a href="#conflicts" className={meeting.conflicts.length ? "chip chip-conflicts" : "chip"}>
            {meeting.conflicts.length} {meeting.conflicts.length === 1 ? "conflict" : "conflicts"}
          </a>{" "}
          <a href="#issues" className={meeting.issues.length ? "chip chip-issues" : "chip"}>
            {meeting.issues.length} {meeting.issues.length === 1 ? "issue" : "issues"}
          </a>
        </p>
      </header>

      <section aria-labelledby="fields-heading">
        <h3 id="fields-heading">Fields</h3>
        <FieldTable meeting={meeting} timeZone={timeZone} />
      </section>
      <section id="conflicts" aria-labelledby="conflicts-heading">
        <h3 id="conflicts-heading">Conflicts between sources</h3>
        <ConflictList conflicts={meeting.conflicts} timeZone={timeZone} />
      </section>
      <section id="issues" aria-labelledby="issues-heading">
        <h3 id="issues-heading">Data quality issues</h3>
        <IssueList issues={meeting.issues} />
      </section>
      <section aria-labelledby="match-heading">
        <h3 id="match-heading">
          {meeting.match_status === "matched" ? "Why these records were matched" : "Matching"}
        </h3>
        <MatchExplanation meeting={meeting} threshold={threshold} />
      </section>
      <section aria-labelledby="duplicates-heading">
        <h3 id="duplicates-heading">Superseded duplicates</h3>
        <DuplicateList duplicates={meeting.duplicates} timeZone={timeZone} />
      </section>
      <section aria-labelledby="raw-heading">
        <h3 id="raw-heading">Raw source records</h3>
        <RawRecords sources={meeting.sources} />
      </section>
    </article>
  );
}
