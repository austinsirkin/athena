import { useState, type FormEvent } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import { useApi } from "../api/ApiContext";
import type { AthenaApi, CaseInput } from "../api/client";
import { errorMessage, isApiError } from "../api/errors";
import type { AttributeDefinition, Attributes, Case, Tag, TagCategory, User, Project } from "../api/schemas";
import { useCurrentUser } from "../auth/AuthContext";
import { isAdmin } from "../auth/roles";
import { AttributeFields, validateAttributes } from "../components/AttributeFields";
import { SelectField, TextArea, TextField } from "../components/Field";
import { ErrorState, Notice, Spinner } from "../components/Feedback";
import { TagPicker } from "../components/TagPicker";
import { isNotFound, useAsync } from "../lib/hooks";
import { NotFoundPage } from "./ErrorPages";

export const TITLE_MAX = 200;
export const DESCRIPTION_MAX = 20000;

interface FormData {
  existing: Case | null;
  definitions: AttributeDefinition[];
  tags: Tag[];
  categories: TagCategory[];
  projects: Project[];
  users: User[];
}

export async function loadCaseFormData(api: AthenaApi, id: string | undefined): Promise<FormData> {
  const [existing, definitions, tags, categories, projects, users] = await Promise.all([
    id ? api.getCase(id) : Promise.resolve(null),
    api.listAttributes("case"),
    api.searchTags({ applies_to: "case" }),
    api.listCategories(),
    api.searchProjects(),
    api.searchUsers({}),
  ]);
  return { existing, definitions, tags, categories, projects, users };
}

export function validateCaseInput(input: CaseInput, definitions: AttributeDefinition[]): Record<string, string> {
  const errors: Record<string, string> = {};
  const title = input.title.trim();
  if (!title) errors.title = "Enter a title.";
  else if (title.length > TITLE_MAX) errors.title = `Use at most ${TITLE_MAX} characters.`;
  if (input.description.length > DESCRIPTION_MAX) errors.description = `Use at most ${DESCRIPTION_MAX} characters.`;
  return { ...errors, ...validateAttributes(definitions, input.attributes) };
}

function initialInput(existing: Case | null, presetProject: string | null): CaseInput {
  return {
    title: existing?.title ?? "",
    description: existing?.description ?? "",
    project: existing?.project?.id ?? presetProject,
    assignee: existing?.assignee?.id ?? null,
    tags: existing?.tags.map((t) => t.id) ?? [],
    attributes: { ...(existing?.attributes ?? {}) },
  };
}

function CaseForm({
  data,
  presetProject,
  onSaved,
  onReload,
}: {
  data: FormData;
  presetProject: string | null;
  onSaved(c: Case): void;
  onReload(): void;
}) {
  const api = useApi();
  const user = useCurrentUser();
  const [input, setInput] = useState<CaseInput>(() => initialInput(data.existing, presetProject));
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<{ message: string; stale: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const editing = data.existing !== null;

  const set = <K extends keyof CaseInput>(key: K, value: CaseInput[K]) => setInput((prev) => ({ ...prev, [key]: value }));
  const setAttribute = (key: string, value: Attributes[string]) =>
    setInput((prev) => ({ ...prev, attributes: { ...prev.attributes, [key]: value } }));

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    const clientErrors = validateCaseInput(input, data.definitions);
    setErrors(clientErrors);
    setFormError(null);
    if (Object.keys(clientErrors).length) return;
    setBusy(true);
    const payload: CaseInput = { ...input, title: input.title.trim() };
    try {
      const saved = data.existing
        ? await api.updateCase(data.existing.id, { ...payload, expected_version: data.existing.version })
        : await api.createCase(payload);
      onSaved(saved);
    } catch (error) {
      const fieldErrors: Record<string, string> = {};
      if (isApiError(error)) for (const [k, v] of Object.entries(error.fieldErrors)) if (v[0]) fieldErrors[k] = v[0];
      setErrors(fieldErrors);
      setFormError({
        message: errorMessage(error),
        stale: isApiError(error) && error.code === "stale_version",
      });
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} noValidate className="card form">
      {formError && (
        <Notice kind="error" focusOnShow>
          {formError.message}{" "}
          {formError.stale && (
            <button type="button" className="btn btn--secondary btn--small" onClick={onReload}>
              Reload case
            </button>
          )}
        </Notice>
      )}
      {editing && (
        <p className="muted">
          Case id <span className="mono">{data.existing!.id}</span> is permanent and can't be changed.
        </p>
      )}
      <TextField label="Title" value={input.title} maxLength={TITLE_MAX} onChange={(e) => set("title", e.target.value)} error={errors.title} required />
      <TextArea label="Description" value={input.description} maxLength={DESCRIPTION_MAX} onChange={(e) => set("description", e.target.value)} error={errors.description} />
      <div className="form__row">
        <SelectField label="Project" value={input.project ?? ""} onChange={(e) => set("project", e.target.value || null)} error={errors.project}>
          <option value="">No project</option>
          {data.projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </SelectField>
        <SelectField label="Assignee" value={input.assignee ?? ""} onChange={(e) => set("assignee", e.target.value || null)} error={errors.assignee}>
          <option value="">Unassigned</option>
          {data.users
            .filter((u) => u.is_active || u.id === input.assignee)
            .map((u) => (
              <option key={u.id} value={u.id}>
                {u.name}
              </option>
            ))}
        </SelectField>
      </div>
      <TagPicker
        entity="case"
        tags={data.tags}
        categories={data.categories}
        value={input.tags}
        onChange={(tags) => set("tags", tags)}
        isAdmin={isAdmin(user.role)}
        error={errors.tags}
      />
      <AttributeFields definitions={data.definitions} values={input.attributes} onChange={setAttribute} errors={errors} />
      <div className="form__actions">
        <button type="submit" className="btn btn--primary" disabled={busy}>
          {busy ? "Saving…" : editing ? "Save changes" : "Create case"}
        </button>
        <Link to={editing ? `/cases/${data.existing!.id}` : "/"} className="btn btn--secondary">
          Cancel
        </Link>
      </div>
    </form>
  );
}

export function CaseFormPage({ mode }: { mode: "create" | "edit" }) {
  const api = useApi();
  const navigate = useNavigate();
  const { id } = useParams();
  const [params] = useSearchParams();
  const { state, reload } = useAsync(() => loadCaseFormData(api, mode === "edit" ? id : undefined), [api, id, mode]);

  if (state.status === "loading") return <Spinner label="Loading form" />;
  if (state.status === "error") {
    if (isNotFound(state.error)) return <NotFoundPage what="case" />;
    return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  }
  return (
    <section className="page page--form">
      <header className="page__header">
        <div>
          <p className="eyebrow">{mode === "create" ? "New case" : "Update case"}</p>
          <h1>{mode === "create" ? "Create case" : state.data.existing?.title}</h1>
        </div>
      </header>
      <CaseForm
        key={state.data.existing?.version ?? "new"}
        data={state.data}
        presetProject={params.get("project")}
        onReload={reload}
        onSaved={(c) => navigate(`/cases/${c.id}`, { state: { saved: true } })} />
    </section>
  );
}
