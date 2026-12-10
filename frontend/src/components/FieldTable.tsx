import type { FieldName, FieldScalar, UnifiedMeeting } from "../api/types";
import { formatFieldValue, isHttpUrl } from "../lib/format";
import { FIELD_ROWS } from "../lib/labels";
import { SourceBadge, StatusPill } from "./Badges";

interface Props {
  meeting: UnifiedMeeting;
  timeZone: string;
}

/** Field | CRM | Calendar | Shown | From | Status, one row per field. */
export function FieldTable({ meeting, timeZone }: Props) {
  // Fields whose difference is explained by another field's conflict, e.g. location by a mode conflict.
  const explainedBy = new Map<string, string>();
  for (const conflict of meeting.conflicts) {
    for (const related of conflict.related_fields) explainedBy.set(related, conflict.field);
  }

  return (
    <table className="field-table">
      <caption className="visually-hidden">Field values by source</caption>
      <thead>
        <tr>
          <th scope="col">Field</th>
          <th scope="col">CRM</th>
          <th scope="col">Calendar</th>
          <th scope="col">Shown</th>
          <th scope="col">From</th>
          <th scope="col">Status</th>
        </tr>
      </thead>
      <tbody>
        {FIELD_ROWS.map(({ field, label }) => {
          const value = meeting.fields[field];
          const related = explainedBy.get(field);
          return (
            <tr key={field} className={value.status === "conflict" ? "row-conflict" : undefined}>
              <th scope="row">{label}</th>
              <td>
                <Value field={field} value={value.values.crm} timeZone={timeZone} />
              </td>
              <td>
                <Value field={field} value={value.values.calendar} timeZone={timeZone} />
              </td>
              <td>
                <Value field={field} value={value.value} timeZone={timeZone} />
              </td>
              <td>{value.source ? <SourceBadge source={value.source} /> : "—"}</td>
              <td>
                <StatusPill status={value.status} />
                <span className="reason">{value.reason}</span>
                {related && <span className="reason">see {related} conflict</span>}
              </td>
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}

function Value({ field, value, timeZone }: { field: FieldName; value: FieldScalar; timeZone: string }) {
  const text = formatFieldValue(field, value, timeZone);
  if (Array.isArray(text)) {
    return (
      <ul className="plain-list">
        {text.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    );
  }
  if (field === "meeting_link" && isHttpUrl(text)) {
    return (
      <a href={text} target="_blank" rel="noopener noreferrer">
        {text}
      </a>
    );
  }
  return <>{text}</>;
}
