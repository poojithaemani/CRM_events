import type { ReactNode } from "react";

interface Props {
  kind: "loading" | "error" | "empty";
  children: ReactNode;
  action?: { label: string; onClick: () => void };
}

/** A loading, error or empty-state message, with an optional action button (e.g. Retry). */
export function StatusMessage({ kind, children, action }: Props) {
  return (
    <div className={`status-message status-message-${kind}`} role={kind === "error" ? "alert" : "status"}>
      <p>{children}</p>
      {action && (
        <button type="button" onClick={action.onClick}>
          {action.label}
        </button>
      )}
    </div>
  );
}
