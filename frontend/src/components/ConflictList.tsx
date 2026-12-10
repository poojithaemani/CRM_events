import type { Conflict } from "../api/types";
import { formatDateTime } from "../lib/format";
import { fieldLabel, SOURCE_LABEL } from "../lib/labels";
import { SeverityBadge } from "./Badges";

interface Props {
  conflicts: Conflict[];
  timeZone: string;
}

/** Fields whose conflict values are ISO date-times, formatted like the field table. */
const TIME_FIELDS = new Set(["start", "end"]);

/** One card per disagreement between the two sources. */
export function ConflictList({ conflicts, timeZone }: Props) {
  if (conflicts.length === 0) return <p className="muted">No conflicts between sources.</p>;
  return (
    <ul className="cards">
      {conflicts.map((conflict) => {
        const show = (value: string | null) =>
          value === null ? "—" : TIME_FIELDS.has(conflict.field) ? formatDateTime(value, timeZone) : value;
        return (
          <li key={conflict.field} className={`card conflict-card severity-border-${conflict.severity}`}>
            <p className="card-title">
              <SeverityBadge severity={conflict.severity} /> <strong>{fieldLabel(conflict.field)}</strong>
              {conflict.related_fields.length > 0 && (
                <span className="muted"> (also affects: {conflict.related_fields.map(fieldLabel).join(", ")})</span>
              )}
            </p>
            <dl className="conflict-values">
              <dt>CRM:</dt>
              <dd>{show(conflict.crm)}</dd>
              <dt>Calendar:</dt>
              <dd>{show(conflict.calendar)}</dd>
              <dt>Shown:</dt>
              <dd>{show(conflict.shown)}</dd>
            </dl>
            <p>{conflict.message}</p>
            {conflict.newer_source && (
              <p className="muted">
                {SOURCE_LABEL[conflict.newer_source]} record was created more recently (hint only)
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}
