// Small labelled badges. Colour is always paired with text, never used alone.
import type { FieldStatus, MatchStatus, Severity, Source } from "../api/types";
import { FIELD_STATUS_LABEL, MATCH_DESCRIPTION, MATCH_LABEL, SEVERITY_LABEL, SOURCE_LABEL } from "../lib/labels";

export function SourceBadge({ source, id }: { source: Source; id?: string }) {
  return (
    <span className={`badge source-${source}`}>
      {SOURCE_LABEL[source]}
      {id && <span className="badge-id"> {id}</span>}
    </span>
  );
}

export function MatchBadge({ status }: { status: MatchStatus }) {
  return (
    <span className={`badge match-${status}`} title={MATCH_DESCRIPTION[status]}>
      {MATCH_LABEL[status]}
    </span>
  );
}

export function StatusPill({ status }: { status: FieldStatus }) {
  return <span className={`pill status-${status}`}>{FIELD_STATUS_LABEL[status]}</span>;
}

export function SeverityBadge({ severity }: { severity: Severity }) {
  return <span className={`badge severity-${severity}`}>{SEVERITY_LABEL[severity]}</span>;
}
