import type { SyncReport } from "../api/types";
import { formatDateTime } from "../lib/format";
import { SourceBadge } from "./Badges";

interface Props {
  report: SyncReport;
  timeZone: string;
  /** Filter the meeting list to one record id. */
  onPickId: (id: string) => void;
}

export function SyncReportPanel({ report, timeZone, onPickId }: Props) {
  const { counts } = report;
  const tiles: Array<[string, number]> = [
    ["CRM records", counts.crm_records],
    ["Calendar records", counts.calendar_records],
    ["Meetings", counts.meetings],
    ["Matched", counts.matched],
    ["CRM only", counts.crm_only],
    ["Calendar only", counts.calendar_only],
    ["Superseded duplicates", counts.superseded],
    ["High conflicts", counts.conflicts_high],
    ["Low conflicts", counts.conflicts_low],
    ["Data issues", counts.issues],
  ];

  return (
    <article className="sync-report" aria-labelledby="report-title">
      <h2 id="report-title">Sync report</h2>
      <p className="muted">Generated {formatDateTime(report.generated_at, timeZone)}</p>

      <dl className="count-grid">
        {tiles.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{value}</dd>
          </div>
        ))}
      </dl>

      <section aria-labelledby="unmatched-heading">
        <h3 id="unmatched-heading">Unmatched records</h3>
        <UnmatchedIds label="CRM" ids={report.unmatched_crm} onPickId={onPickId} />
        <UnmatchedIds label="Calendar" ids={report.unmatched_calendar} onPickId={onPickId} />
      </section>

      <section aria-labelledby="groups-heading">
        <h3 id="groups-heading">Duplicate groups</h3>
        {report.duplicate_groups.length === 0 ? (
          <p className="muted">None.</p>
        ) : (
          <ul>
            {report.duplicate_groups.map((group) => (
              <li key={`${group.source}-${group.primary_id}`}>
                <SourceBadge source={group.source} id={group.primary_id} /> kept; superseded{" "}
                {group.superseded_ids.join(", ")}. {group.reasons.join("; ")}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-labelledby="issue-counts-heading">
        <h3 id="issue-counts-heading">Issues by type</h3>
        <table>
          <thead>
            <tr>
              <th scope="col">Code</th>
              <th scope="col">Count</th>
            </tr>
          </thead>
          <tbody>
            {Object.entries(report.issue_counts).map(([code, count]) => (
              <tr key={code}>
                <th scope="row">
                  <code>{code}</code>
                </th>
                <td>{count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section aria-labelledby="settings-heading">
        <h3 id="settings-heading">Settings in effect</h3>
        <dl className="settings">
          {Object.entries(report.settings).map(([key, value]) => (
            <div key={key}>
              <dt>{key}</dt>
              <dd>{Array.isArray(value) ? value.join(", ") : String(value)}</dd>
            </div>
          ))}
        </dl>
      </section>

      <section aria-labelledby="assumptions-heading">
        <h3 id="assumptions-heading">Assumptions</h3>
        <ul>
          {report.assumptions.map((assumption) => (
            <li key={assumption}>{assumption}</li>
          ))}
        </ul>
      </section>
    </article>
  );
}

function UnmatchedIds({ label, ids, onPickId }: { label: string; ids: string[]; onPickId: (id: string) => void }) {
  return (
    <p>
      {label}:{" "}
      {ids.length === 0
        ? "none"
        : ids.map((id) => (
            <button key={id} type="button" className="link-button" onClick={() => onPickId(id)}>
              {id}
            </button>
          ))}
    </p>
  );
}
