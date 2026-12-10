import type { Issue } from "../api/types";
import { SourceBadge } from "./Badges";

/** Data-quality issues of the meeting's records: problems within one record, not disagreements between sources. */
export function IssueList({ issues }: { issues: Issue[] }) {
  if (issues.length === 0) return <p className="muted">No data quality issues.</p>;
  return (
    <table className="issue-table">
      <thead>
        <tr>
          <th scope="col">Severity</th>
          <th scope="col">Code</th>
          <th scope="col">Source</th>
          <th scope="col">Field</th>
          <th scope="col">Message</th>
        </tr>
      </thead>
      <tbody>
        {issues.map((issue, index) => (
          <tr key={`${issue.source_id}-${issue.code}-${issue.field ?? ""}-${index}`}>
            <td>
              <span className={`badge issue-${issue.severity}`}>{issue.severity}</span>
            </td>
            <td>
              <code>{issue.code}</code>
            </td>
            <td>
              <SourceBadge source={issue.source} id={issue.source_id} />
            </td>
            <td>{issue.field ?? "—"}</td>
            <td>{issue.message}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
