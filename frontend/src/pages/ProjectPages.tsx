import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { useApi } from "../api/ApiContext";
import type { AthenaApi, ProjectInput } from "../api/client";
import { errorMessage, isApiError } from "../api/errors";
import { isReviewWorkflow, type CaseSummary, type Project } from "../api/schemas";
import { useCurrentUser } from "../auth/AuthContext";
import { canCreateCases, isAdmin } from "../auth/roles";
import { AttributeFields, AttributeList, validateAttributes } from "../components/AttributeFields";
import { ConfirmButton } from "../components/ConfirmButton";
import { SelectField, TextArea, TextField } from "../components/Field";
import { EmptyState, ErrorState, Notice, Spinner } from "../components/Feedback";
import { TagList } from "../components/TagChip";
import { TagPicker } from "../components/TagPicker";
import { formatDateTime } from "../lib/format";
import { isNotFound, useAsync, useDebouncedValue } from "../lib/hooks";
import { NotFoundPage } from "./ErrorPages";
import { ProjectBoard } from "./ProjectBoard";

export function ProjectsPage() {
  const api = useApi();
  const me = useCurrentUser();
  const { state, reload } = useAsync(() => api.searchProjects(), [api]);
  return (
    <section className="page">
      <header className="page__header">
        <h1>Projects</h1>
        {isAdmin(me.role) && (
          <Link to="/projects/new" className="btn btn--primary">
            New project
          </Link>
        )}
      </header>
      <div className="card">
        {state.status === "loading" && <Spinner label="Loading projects" />}
        {state.status === "error" && <ErrorState error={state.error} message={state.message} onRetry={reload} />}
        {state.status === "success" &&
          (state.data.length ? (
            <ul className="project-cards">
              {state.data.map((p) => (
                <li key={p.id} className="project-card">
                  <Link to={`/projects/${p.id}`}>{p.name}</Link>
                  <p className="muted">{p.description || "No description."}</p>
                  <p className="muted small">Workflow: {p.workflow.name}</p>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState title="No projects yet" />
          ))}
      </div>
    </section>
  );
}

async function loadProject(api: AthenaApi, id: string) {
  const [project, definitions] = await Promise.all([api.getProject(id), api.listAttributes("project")]);
  return { project, definitions };
}

/**
 * Find existing cases by id or text and add them to this project, without
 * leaving the project page. Each add is a normal case update (with the
 * case's version, so a concurrent edit is never overwritten).
 */
export function AddCasesPanel({ project, onAdded }: { project: Project; onAdded(): void }) {
  const api = useApi();
  const [q, setQ] = useState("");
  const debounced = useDebouncedValue(q.trim(), 150);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ kind: "success" | "error"; text: string } | null>(null);
  const [added, setAdded] = useState<string[]>([]);
  const results = useAsync(
    () => (debounced ? api.searchCases({ q: debounced, limit: 10 }) : Promise.resolve([] as CaseSummary[])),
    [api, debounced],
  );

  const add = async (c: CaseSummary) => {
    setBusy(c.id);
    setMessage(null);
    try {
      const current = await api.getCase(c.id);
      await api.updateCase(c.id, { project: project.id, expected_version: current.version });
      setAdded((ids) => [...ids, c.id]);
      setMessage({ kind: "success", text: `Added "${c.title}" to ${project.name}.` });
      onAdded();
    } catch (error) {
      setMessage({ kind: "error", text: errorMessage(error) });
    } finally {
      setBusy(null);
    }
  };

  const found = results.state.status === "success" ? results.state.data : [];
  return (
    <div className="add-cases" role="search">
      <TextField
        label="Find a case to add"
        hint="Case id or text from its title or description."
        type="search"
        value={q}
        maxLength={200}
        onChange={(e) => setQ(e.target.value)}
      />
      <div aria-live="polite">{message && <Notice kind={message.kind}>{message.text}</Notice>}</div>
      {results.state.status === "loading" && debounced && <Spinner label="Searching" />}
      {results.state.status === "error" && <p className="field__error">{results.state.message}</p>}
      {debounced && results.state.status === "success" && !found.length && <p className="muted">No matching cases.</p>}
      {found.length > 0 && (
        <ul className="plain-list add-cases__results" aria-label="Matching cases">
          {found.map((c) => {
            const here = c.project?.id === project.id || added.includes(c.id);
            return (
              <li key={c.id} className="add-cases__row">
                <span>
                  <span className="mono muted">{c.id}</span> <Link to={`/cases/${c.id}`}>{c.title}</Link>
                  {c.project && c.project.id !== project.id && <span className="muted small"> (now in {c.project.name})</span>}
                </span>
                {here ? (
                  <span className="muted small">In this project</span>
                ) : (
                  <button type="button" className="btn btn--secondary btn--small" disabled={busy !== null} onClick={() => void add(c)} aria-label={`Add ${c.title} to ${project.name}`}>
                    {busy === c.id ? "Adding…" : c.project ? "Move here" : "Add"}
                  </button>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

function MemberManager({ project, onChange }: { project: Project; onChange(p: Project): void }) {
  const api = useApi();
  const users = useAsync(() => api.searchUsers({}), [api]);
  const [selected, setSelected] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const run = async (action: () => Promise<Project>) => {
    setBusy(true);
    setError(null);
    try {
      onChange(await action());
      setSelected("");
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const candidates = users.state.status === "success" ? users.state.data.filter((u) => u.is_active && !(project.members ?? []).some((m) => m.id === u.id)) : [];

  return (
    <div className="members">
      <ul className="plain-list">
        {(project.members ?? []).map((m) => (
          <li key={m.id} className="members__row">
            <Link to={`/users/${m.id}`}>{m.name}</Link>
            <button type="button" className="btn btn--link" disabled={busy} onClick={() => void run(() => api.removeMember(project.id, m.id))} aria-label={`Remove ${m.name}`}>
              Remove
            </button>
          </li>
        ))}
      </ul>
      <div className="members__add">
        <SelectField label="Add member" value={selected} onChange={(e) => setSelected(e.target.value)} disabled={busy || users.state.status !== "success"}>
          <option value="">Choose a person</option>
          {candidates.map((u) => (
            <option key={u.id} value={u.id}>
              {u.name}
            </option>
          ))}
        </SelectField>
        <button type="button" className="btn btn--secondary" disabled={!selected || busy} onClick={() => void run(() => api.addMember(project.id, selected))}>
          Add
        </button>
      </div>
      {users.state.status === "error" && <p className="field__error">{users.state.message}</p>}
      {error && (
        <p className="field__error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}

export function ProjectPage() {
  const api = useApi();
  const me = useCurrentUser();
  const navigate = useNavigate();
  const { id = "" } = useParams();
  const { state, reload, setData } = useAsync(() => loadProject(api, id), [api, id]);
  const [deleteError, setDeleteError] = useState<string | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [boardKey, setBoardKey] = useState(0);
  const [adding, setAdding] = useState(false);

  if (state.status === "loading") return <Spinner label="Loading project" />;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFoundPage what="project" />;
    return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  }
  const { project, definitions } = state.data;
  const canEditCases = canCreateCases(me.role);
  const admin = isAdmin(me.role);

  const remove = async () => {
    setDeleting(true);
    setDeleteError(null);
    try {
      await api.deleteProject(project.id);
      navigate("/projects", { replace: true });
    } catch (error) {
      setDeleteError(errorMessage(error));
      setDeleting(false);
    }
  };

  return (
    <article className="page">
      <header className="page__header">
        <div>
          <p className="eyebrow mono">{project.id}</p>
          <h1>{project.name}</h1>
        </div>
        <div className="page__actions">
          {canEditCases && (
            <Link to={`/cases/new?project=${project.id}`} className="btn btn--primary">
              Create case here
            </Link>
          )}
          {canEditCases && (
            <button type="button" className="btn btn--secondary" aria-expanded={adding} aria-controls="add-cases" onClick={() => setAdding((a) => !a)}>
              {adding ? "Done adding" : "Add existing cases"}
            </button>
          )}
          {admin && (
            <Link to={`/projects/${project.id}/edit`} className="btn btn--secondary">
              Update project
            </Link>
          )}
          {admin && <ConfirmButton label="Delete" confirmLabel="Delete project" prompt="Delete this project?" onConfirm={() => void remove()} busy={deleting} />}
        </div>
      </header>
      {deleteError && <Notice kind="error">{deleteError}</Notice>}
      <div className="grid">
        <div className="card">
          <h2>About</h2>
          {project.description ? <p className="prewrap">{project.description}</p> : <p className="muted">No description.</p>}
          <h2>Review workflow</h2>
          <p>{project.workflow.name}</p>
          <h2>Tags</h2>
          <TagList tags={project.tags} />
          {definitions.length > 0 && (
            <>
              <h2>Custom fields</h2>
              <AttributeList definitions={definitions} values={project.attributes} />
            </>
          )}
          <p className="muted">Updated {formatDateTime(project.updated_at)}</p>
        </div>
        <aside className="card">
          <h2>Members</h2>
          {admin ? (
            <MemberManager project={project} onChange={(p) => setData({ ...state.data, project: p })} />
          ) : project.members?.length ? (
            <ul className="plain-list">
              {project.members.map((m) => (
                <li key={m.id}>
                  <Link to={`/users/${m.id}`}>{m.name}</Link>
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No members.</p>
          )}
        </aside>
      </div>
      {adding && canEditCases && (
        <section className="card" id="add-cases" aria-labelledby="add-cases-heading">
          <h2 id="add-cases-heading">Add existing cases</h2>
          <AddCasesPanel project={project} onAdded={() => setBoardKey((k) => k + 1)} />
        </section>
      )}
      <section className="card" aria-labelledby="board-heading">
        <h2 id="board-heading">Cases</h2>
        <ProjectBoard projectId={project.id} canMove={canEditCases} refreshKey={boardKey} />
      </section>
    </article>
  );
}

async function loadProjectForm(api: AthenaApi, id: string | undefined) {
  const [existing, definitions, tags, categories] = await Promise.all([
    id ? api.getProject(id) : Promise.resolve(null),
    api.listAttributes("project"),
    api.searchTags({ applies_to: "project" }),
    api.listCategories(),
  ]);
  return { existing, definitions, tags, categories };
}

export function ProjectFormPage({ mode }: { mode: "create" | "edit" }) {
  const api = useApi();
  const navigate = useNavigate();
  const { id } = useParams();
  const { state, reload } = useAsync(() => loadProjectForm(api, mode === "edit" ? id : undefined), [api, id, mode]);
  const [form, setForm] = useState<ProjectInput | null>(null);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  if (state.status === "loading") return <Spinner label="Loading form" />;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFoundPage what="project" />;
    return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  }
  const { existing, definitions, tags, categories } = state.data;
  const workflows = categories.filter(isReviewWorkflow);
  const values: ProjectInput = form ?? {
    name: existing?.name ?? "",
    description: existing?.description ?? "",
    workflow: existing?.workflow.id ?? (workflows.length === 1 ? workflows[0]!.id : ""),
    tags: existing?.tags.map((t) => t.id) ?? [],
    attributes: { ...(existing?.attributes ?? {}) },
  };
  const set = <K extends keyof ProjectInput>(key: K, value: ProjectInput[K]) => setForm({ ...values, [key]: value });

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const clientErrors: Record<string, string> = { ...validateAttributes(definitions, values.attributes) };
    if (!values.name.trim()) clientErrors.name = "Enter a name.";
    if (!values.workflow) clientErrors.workflow = "Choose a review workflow.";
    else if (values.name.trim().length > 150) clientErrors.name = "Use at most 150 characters.";
    setErrors(clientErrors);
    setFormError(null);
    if (Object.keys(clientErrors).length) return;
    setBusy(true);
    const payload = { ...values, name: values.name.trim() };
    try {
      const saved = existing
        ? await api.updateProject(existing.id, { ...payload, expected_version: existing.version })
        : await api.createProject(payload);
      navigate(`/projects/${saved.id}`);
    } catch (error) {
      const fieldErrors: Record<string, string> = {};
      if (isApiError(error)) for (const [k, v] of Object.entries(error.fieldErrors)) if (v[0]) fieldErrors[k] = v[0];
      setErrors(fieldErrors);
      setFormError(errorMessage(error));
      setBusy(false);
    }
  };

  return (
    <section className="page page--form">
      <header className="page__header">
        <div>
          <p className="eyebrow">{existing ? "Update project" : "New project"}</p>
          <h1>{existing ? existing.name : "Create project"}</h1>
        </div>
      </header>
      <form onSubmit={submit} noValidate className="card form">
        {formError && <Notice kind="error" focusOnShow>{formError}</Notice>}
        {existing && (
          <p className="muted">
            Project id <span className="mono">{existing.id}</span> is permanent and can't be changed.
          </p>
        )}
        <TextField label="Name" value={values.name} maxLength={150} onChange={(e) => set("name", e.target.value)} error={errors.name} required />
        <TextArea label="Description" value={values.description} maxLength={5000} onChange={(e) => set("description", e.target.value)} error={errors.description} />
        {workflows.length ? (
          <SelectField
            label="Review workflow"
            hint="The type of record every case in this project is. Its steps are the columns of the project's board."
            value={values.workflow}
            onChange={(e) => set("workflow", e.target.value)}
            error={errors.workflow}
            required
          >
            <option value="">Choose a workflow</option>
            {workflows.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name} ({w.tags.filter((t) => t.is_active).map((t) => t.name).join(" → ")})
              </option>
            ))}
          </SelectField>
        ) : (
          <Notice kind="error">
            Every project needs a review workflow, which is the type of record its cases are, and there isn't one yet. Create one under{" "}
            <Link to="/admin/tags">Tags &amp; review steps</Link>: an exclusive category used on cases, with at least one step.
          </Notice>
        )}
        <TagPicker entity="project" tags={tags} categories={categories} value={values.tags} onChange={(t) => set("tags", t)} isAdmin error={errors.tags} />
        <AttributeFields definitions={definitions} values={values.attributes} onChange={(k, v) => set("attributes", { ...values.attributes, [k]: v })} errors={errors} />
        <div className="form__actions">
          <button type="submit" className="btn btn--primary" disabled={busy || !workflows.length}>
            {busy ? "Saving…" : existing ? "Save changes" : "Create project"}
          </button>
          <Link to={existing ? `/projects/${existing.id}` : "/projects"} className="btn btn--secondary">
            Cancel
          </Link>
        </div>
      </form>
    </section>
  );
}
