import { useState } from "react";
import { Link, useLocation, useNavigate, useParams } from "react-router";

import { useApi } from "../api/ApiContext";
import { errorMessage } from "../api/errors";
import { useCurrentUser } from "../auth/AuthContext";
import { canEditCases, isAdmin } from "../auth/roles";
import { AttributeList } from "../components/AttributeFields";
import { ConfirmButton } from "../components/ConfirmButton";
import { ErrorState, Notice, Spinner } from "../components/Feedback";
import { ReviewPanel } from "../components/ReviewPanel";
import { TagList } from "../components/TagChip";
import { formatDateTime } from "../lib/format";
import { changeLines, describeAction } from "../lib/history";
import { isNotFound, useAsync } from "../lib/hooks";
import { NotFoundPage } from "./ErrorPages";

function CaseHistory({ id, version }: { id: string; version: number }) {
  const api = useApi();
  const { state, reload } = useAsync(() => api.history("case", id), [api, id, version]);
  if (state.status === "loading") return <Spinner label="Loading history" />;
  if (state.status === "error") return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  if (!state.data.length) return <p className="muted">No history yet.</p>;
  return (
    <ol className="history">
      {state.data.map((event, i) => (
        <li key={`${event.occurred_at}-${i}`}>
          <p>
            <strong>{event.actor?.name ?? "System"}</strong> {describeAction(event)}{" "}
            <time dateTime={event.occurred_at} className="muted">
              {formatDateTime(event.occurred_at)}
            </time>
          </p>
          {changeLines(event).length > 0 && (
            <ul className="history__changes">
              {changeLines(event).map((line) => (
                <li key={line.field}>
                  <span className="mono">{line.field}</span>: {line.text}
                </li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ol>
  );
}

export function CasePage() {
  const api = useApi();
  const user = useCurrentUser();
  const navigate = useNavigate();
  const location = useLocation();
  const { id = "" } = useParams();
  const { state, reload } = useAsync(
    () => Promise.all([api.getCase(id), api.listAttributes("case")]),
    [api, id],
  );
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const justSaved = (location.state as { saved?: boolean } | null)?.saved === true;

  if (state.status === "loading") return <Spinner label="Loading case" />;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFoundPage what="case" />;
    return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  }
  const [c, definitions] = state.data;
  // The server's per-case permissions win; fall back to the role if absent.
  const canEdit = c.permissions?.can_edit ?? canEditCases(user.role);
  const canDelete = c.permissions?.can_delete ?? isAdmin(user.role);

  const remove = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteCase(c.id, c.version);
      navigate("/", { replace: true, state: { deleted: c.id } });
    } catch (error) {
      setDeleteError(errorMessage(error));
      setDeleting(false);
    }
  };

  return (
    <article className="page">
      <header className="page__header">
        <div>
          <p className="eyebrow mono">{c.id}</p>
          <h1>{c.title}</h1>
        </div>
        <div className="page__actions">
          {canEdit && (
            <Link to={`/cases/${c.id}/edit`} className="btn btn--primary">
              Update case
            </Link>
          )}
          {canDelete && (
            <ConfirmButton label="Delete" confirmLabel="Delete case" prompt="Delete this case permanently?" onConfirm={() => void remove()} busy={deleting} />
          )}
        </div>
      </header>
      {justSaved && <Notice kind="success">Case saved.</Notice>}
      {deleteError && <Notice kind="error">{deleteError}</Notice>}
      <div className="grid">
        <div className="card">
          <h2>Description</h2>
          {c.description ? <p className="prewrap">{c.description}</p> : <p className="muted">No description.</p>}
          <h2>Tags</h2>
          <TagList tags={c.tags} />
          {definitions.length > 0 && (
            <>
              <h2>Custom fields</h2>
              <AttributeList definitions={definitions} values={c.attributes} />
            </>
          )}
        </div>
        <aside className="card">
          <h2>Review status</h2>
          <ReviewPanel c={c} onMoved={reload} />
          <dl className="details">
            <div>
              <dt>Project</dt>
              <dd>{c.project ? <Link to={`/projects/${c.project.id}`}>{c.project.name}</Link> : "—"}</dd>
            </div>
            <div>
              <dt>Assignee</dt>
              <dd>{c.assignee ? <Link to={`/users/${c.assignee.id}`}>{c.assignee.name}</Link> : "Unassigned"}</dd>
            </div>
            <div>
              <dt>Created</dt>
              <dd>
                {formatDateTime(c.created_at)} by <Link to={`/users/${c.created_by.id}`}>{c.created_by.name}</Link>
              </dd>
            </div>
            <div>
              <dt>Last updated</dt>
              <dd>
                {formatDateTime(c.updated_at)} by <Link to={`/users/${c.updated_by.id}`}>{c.updated_by.name}</Link>
              </dd>
            </div>
            <div>
              <dt>Version</dt>
              <dd>{c.version}</dd>
            </div>
          </dl>
        </aside>
      </div>
      <section className="card">
        <h2>History</h2>
        <CaseHistory id={c.id} version={c.version} />
      </section>
    </article>
  );
}
