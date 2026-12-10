import type { UnifiedMeeting } from "../api/types";
import { formatPercent } from "../lib/format";
import { SIGNALS, SOURCE_NOUN } from "../lib/labels";

interface Props {
  meeting: UnifiedMeeting;
  threshold: number | undefined;
}

/** Why the records were linked: the score against the threshold, and each signal with its evidence. */
export function MatchExplanation({ meeting, threshold }: Props) {
  const { confidence, score_breakdown: breakdown, match_reasons: reasons } = meeting;
  if (confidence === null || breakdown === null) {
    const only = meeting.sources[0]?.system;
    return (
      <p className="muted">
        Only in {only ? SOURCE_NOUN[only] : "one source"}; no record in the other system scored above the match
        threshold.
      </p>
    );
  }
  return (
    <>
      <p>
        Match confidence <strong>{formatPercent(confidence)}</strong>
        {threshold !== undefined && <> (threshold {formatPercent(threshold)})</>}
      </p>
      <table className="signal-table">
        <thead>
          <tr>
            <th scope="col">Signal</th>
            <th scope="col">Weight</th>
            <th scope="col">Score</th>
            <th scope="col">Reason</th>
          </tr>
        </thead>
        <tbody>
          {SIGNALS.map((signal, index) => (
            <tr key={signal.name}>
              <th scope="row">{signal.label}</th>
              <td>{formatPercent(signal.weight)}</td>
              <td>{breakdown[signal.name].toFixed(2)}</td>
              <td>{reasons[index] ?? ""}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </>
  );
}
