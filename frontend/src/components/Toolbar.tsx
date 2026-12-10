interface Props {
  /** The business time zone, once the sync report has said which it is. */
  timeZone: string | undefined;
  showReport: boolean;
  onToggleReport: () => void;
  onSync: () => void;
  syncing: boolean;
  syncMessage: string;
}

export function Toolbar({ timeZone, showReport, onToggleReport, onSync, syncing, syncMessage }: Props) {
  return (
    <header className="toolbar">
      <h1>Event Sync Service</h1>
      {timeZone && <p className="muted">Times shown in {timeZone}</p>}
      <div className="toolbar-actions">
        <button type="button" aria-pressed={showReport} onClick={onToggleReport}>
          Sync report
        </button>
        <button type="button" onClick={onSync} disabled={syncing}>
          {syncing ? "Syncing…" : "Re-sync"}
        </button>
        <span className="sync-message" aria-live="polite">
          {syncMessage}
        </span>
      </div>
    </header>
  );
}
