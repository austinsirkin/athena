import type { ReactNode } from "react";
import { Link } from "react-router";

import { isApiError } from "../api/errors";

export function Spinner({ label = "Loading", fullPage = false }: { label?: string; fullPage?: boolean }) {
  return (
    <div className={fullPage ? "spinner spinner--page" : "spinner"} role="status" aria-live="polite">
      <span className="spinner__dot" aria-hidden="true" />
      <span className="spinner__label">{label}…</span>
    </div>
  );
}

/** Shows a load or save failure, with a retry and a sign-in link when relevant. */
export function ErrorState({
  error,
  message,
  onRetry,
}: {
  error?: unknown;
  message: string;
  onRetry?: () => void;
}) {
  const signedOut = isApiError(error) && error.kind === "unauthenticated";
  return (
    <div className="notice notice--error" role="alert">
      <p>{message}</p>
      <div className="notice__actions">
        {signedOut && <Link to="/login">Sign in</Link>}
        {onRetry && !signedOut && (
          <button type="button" className="btn btn--secondary btn--small" onClick={onRetry}>
            Try again
          </button>
        )}
      </div>
    </div>
  );
}

export function Notice({ kind = "info", children }: { kind?: "info" | "success" | "error"; children: ReactNode }) {
  return (
    <div className={`notice notice--${kind}`} role={kind === "error" ? "alert" : "status"}>
      {children}
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="empty">
      <p className="empty__title">{title}</p>
      {children}
    </div>
  );
}
