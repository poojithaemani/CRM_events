interface Props {
  problem: string;
  /** Whether older data is still being shown. */
  hasData: boolean;
  onRetry: () => void;
  syncing: boolean;
}

/** Shown when the backend reports a sync problem: what went wrong, whether data is stale, and a retry. */
export function HealthBanner({ problem, hasData, onRetry, syncing }: Props) {
  return (
    <div className="health-banner" role="alert">
      <p>
        <strong>Data sync problem:</strong> {problem}
        {hasData && <> — Showing the last good data.</>}
      </p>
      <button type="button" onClick={onRetry} disabled={syncing}>
        {syncing ? "Syncing…" : "Retry sync"}
      </button>
    </div>
  );
}
