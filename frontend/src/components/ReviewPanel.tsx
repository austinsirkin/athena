import { useState } from "react";

import { useApi } from "../api/ApiContext";
import { errorMessage } from "../api/errors";
import type { Case, ReviewStatus } from "../api/schemas";
import { Notice } from "./Feedback";

/** One line saying where the case is in its review. */
export function reviewSummary(review: ReviewStatus): string {
  if (review.complete) return `Complete: approved at "${review.step?.name}".`;
  if (!review.step) return `Not started. First step: "${review.next_step?.name ?? "none"}".`;
  if (review.next_needs_admin) return `At "${review.step.name}", waiting for an Admin to approve.`;
  return `At "${review.step.name}". Next: "${review.next_step?.name ?? "none"}".`;
}

/** The label of the button that moves the case on, or null if there is none. */
export function advanceLabel(review: ReviewStatus): string | null {
  if (!review.can_advance || !review.next_step) return null;
  return review.next_needs_admin ? `Approve (move to ${review.next_step.name})` : `Move to ${review.next_step.name}`;
}

/** Status of the case in its project's workflow, with the next move when the
 * viewer may make it. The API enforces the order; this only offers it. */
export function ReviewPanel({ c, onMoved }: { c: Case; onMoved: () => void }) {
  const api = useApi();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const review = c.review;
  if (!review) return <p className="muted">Add the case to a project to start its review.</p>;
  const label = advanceLabel(review);

  const advance = async () => {
    if (!review.next_step) return;
    setBusy(true);
    setError(null);
    try {
      await api.moveCase(c.id, review.next_step.id, c.version);
      onMoved();
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="review-panel">
      <p>
        <strong>{review.workflow.name}</strong>: {reviewSummary(review)}
      </p>
      {label && (
        <button type="button" className="btn btn--primary" disabled={busy} onClick={() => void advance()}>
          {label}
        </button>
      )}
      {error && <Notice kind="error">{error}</Notice>}
    </div>
  );
}
