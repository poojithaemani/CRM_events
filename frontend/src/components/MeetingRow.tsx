import { useEffect, useRef } from "react";
import type { MeetingSummary } from "../api/types";
import { formatPercent, formatTime } from "../lib/format";
import { MatchBadge } from "./Badges";

interface Props {
  meeting: MeetingSummary;
  selected: boolean;
  onSelect: (id: string) => void;
  timeZone: string;
}

export function MeetingRow({ meeting, selected, onSelect, timeZone }: Props) {
  const cancelled = meeting.status === "cancelled";
  const client = [meeting.client_name, meeting.client_company].filter(Boolean).join(" · ");

  // A deep link (?meeting=…) may select a row far down the list: bring it into view once it is rendered.
  const row = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (selected) row.current?.scrollIntoView({ block: "nearest" });
  }, [selected]);

  return (
    <button
      ref={row}
      type="button"
      className="meeting-row"
      aria-current={selected ? "true" : undefined}
      onClick={() => onSelect(meeting.id)}
    >
      <span className="row-time">{meeting.start ? formatTime(meeting.start, timeZone) : "time unknown"}</span>
      <span className="row-main">
        <span className={cancelled ? "row-title cancelled" : "row-title"}>{meeting.title ?? "(untitled)"}</span>
        {cancelled && <span className="badge status-cancelled-label">Cancelled</span>}
        {client && <span className="row-client muted">{client}</span>}
      </span>
      <span className="row-badges">
        <MatchBadge status={meeting.match_status} />
        {meeting.conflict_count > 0 && (
          <span className={`badge severity-${meeting.max_severity ?? "low"}`}>
            {meeting.conflict_count} {meeting.conflict_count === 1 ? "conflict" : "conflicts"} ({meeting.max_severity})
          </span>
        )}
        {meeting.issue_count > 0 && (
          <span className="badge issues">
            {meeting.issue_count} {meeting.issue_count === 1 ? "issue" : "issues"}
          </span>
        )}
        {meeting.duplicate_count > 0 && <span className="badge duplicate">+{meeting.duplicate_count} superseded</span>}
        {meeting.confidence !== null && (
          <span className="badge confidence" title="Match confidence">
            {formatPercent(meeting.confidence)} match
          </span>
        )}
      </span>
    </button>
  );
}
