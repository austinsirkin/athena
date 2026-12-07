import { useState } from "react";

/**
 * A destructive button that asks for confirmation inline (no browser
 * dialog). The first click reveals "Confirm" and "Cancel".
 */
export function ConfirmButton({
  label,
  confirmLabel,
  prompt,
  onConfirm,
  busy = false,
}: {
  label: string;
  confirmLabel: string;
  prompt: string;
  onConfirm: () => void;
  busy?: boolean;
}) {
  const [asking, setAsking] = useState(false);
  if (!asking) {
    return (
      <button type="button" className="btn btn--danger" onClick={() => setAsking(true)} disabled={busy}>
        {label}
      </button>
    );
  }
  return (
    <div className="confirm" role="group" aria-label={prompt}>
      <span className="confirm__prompt">{prompt}</span>
      <button type="button" className="btn btn--danger" onClick={onConfirm} disabled={busy}>
        {busy ? "Working…" : confirmLabel}
      </button>
      <button type="button" className="btn btn--secondary" onClick={() => setAsking(false)} disabled={busy}>
        Cancel
      </button>
    </div>
  );
}
