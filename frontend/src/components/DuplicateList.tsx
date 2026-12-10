import type { DuplicateRef } from "../api/types";
import { formatDateTime } from "../lib/format";
import { SourceBadge } from "./Badges";

/** Same-source records this meeting superseded. They are kept, not deleted. */
export function DuplicateList({ duplicates, timeZone }: { duplicates: DuplicateRef[]; timeZone: string }) {
  if (duplicates.length === 0) return <p className="muted">No superseded duplicates.</p>;
  return (
    <ul className="cards">
      {duplicates.map((duplicate) => (
        <li key={duplicate.id} className="card">
          <p className="card-title">
            <SourceBadge source={duplicate.system} id={duplicate.id} /> superseded by {duplicate.primary_id}
          </p>
          <p className="muted">
            Created {duplicate.created_at ? formatDateTime(duplicate.created_at, timeZone) : "at an unknown time"}
          </p>
          <p>{duplicate.reason}</p>
          <details>
            <summary>Raw record</summary>
            <pre>{JSON.stringify(duplicate.raw, null, 2)}</pre>
          </details>
        </li>
      ))}
    </ul>
  );
}
