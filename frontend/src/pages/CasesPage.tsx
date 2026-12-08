import { useSearchParams } from "react-router";

import { useApi } from "../api/ApiContext";
import { SelectField, TextField } from "../components/Field";
import { EmptyState, ErrorState, Spinner } from "../components/Feedback";
import { useAsync, useDebouncedValue } from "../lib/hooks";
import { CaseTable } from "./CaseTable";

export const LATEST_LIMIT = 25;

/**
 * Search by any combination of text, project, tag and assignee. Until
 * something is searched for, the page lists everyone's 25 most recently
 * updated cases.
 */
export function CasesPage() {
  const api = useApi();
  const [params, setParams] = useSearchParams();
  const q = params.get("q") ?? "";
  const project = params.get("project") ?? "";
  const tag = params.get("tag") ?? "";
  const assignee = params.get("assignee") ?? "";
  const debouncedQ = useDebouncedValue(q, 150);

  const filters = useAsync(
    () => Promise.all([api.searchProjects(), api.searchTags({ applies_to: "case" }), api.searchUsers({})]),
    [api],
  );
  const hasCriteria = Boolean(debouncedQ.trim() || project || tag || assignee);
  const results = useAsync(
    () =>
      !hasCriteria ? api.latestCases(LATEST_LIMIT) : api.searchCases({
        q: debouncedQ || undefined,
        project: project || undefined,
        tag: tag ? [tag] : undefined,
        assignee: assignee || undefined,
        limit: 50,
      }),
    [api, debouncedQ, project, tag, assignee],
  );

  const update = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true });
  };

  const [projects, tags, users] = filters.state.status === "success" ? filters.state.data : [[], [], []];

  return (
    <section className="page">
      <header className="page__header">
        <h1>Cases</h1>
      </header>
      <div className="card filters" role="search">
        <TextField label="Text or case id" type="search" value={q} maxLength={200} onChange={(e) => update("q", e.target.value)} />
        <SelectField label="Project" value={project} onChange={(e) => update("project", e.target.value)}>
          <option value="">Any project</option>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </SelectField>
        <SelectField label="Tag" value={tag} onChange={(e) => update("tag", e.target.value)}>
          <option value="">Any tag</option>
          {tags.map((t) => (
            <option key={t.id} value={t.id}>
              {t.category ? `${t.category.name}: ${t.name}` : t.name}
            </option>
          ))}
        </SelectField>
        <SelectField label="Assignee" value={assignee} onChange={(e) => update("assignee", e.target.value)}>
          <option value="">Anyone</option>
          {users.map((u) => (
            <option key={u.id} value={u.id}>
              {u.name}
            </option>
          ))}
        </SelectField>
      </div>
      {filters.state.status === "error" && <ErrorState error={filters.state.error} message={filters.state.message} onRetry={filters.reload} />}
      <div className="card">
        {results.state.status === "loading" && <Spinner label="Searching" />}
        {results.state.status === "error" && <ErrorState error={results.state.error} message={results.state.message} onRetry={results.reload} />}
        {results.state.status === "success" &&
          (!hasCriteria ? (
            results.state.data.length ? (
              <>
                <h2>Most recent cases</h2>
                <p className="muted">The {LATEST_LIMIT} most recently updated cases. Search or filter above to find others.</p>
                <CaseTable cases={results.state.data} caption="Most recent cases" />
              </>
            ) : (
              <EmptyState title="No cases yet">
                <p>Cases appear here as soon as someone creates one.</p>
              </EmptyState>
            )
          ) : results.state.data.length ? (
            <CaseTable cases={results.state.data} caption="Matching cases" />
          ) : (
            <EmptyState title="No matching cases" />
          ))}
      </div>
    </section>
  );
}
