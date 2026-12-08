/**
 * Admin CMS for tags. Exclusive categories are review workflows: their tags
 * are the ordered steps, named by Admins (e.g. Triage → Clinical review →
 * Approved). Steps can be renamed, recoloured, reordered and retired.
 */
import { useState, type FormEvent } from "react";

import { useApi } from "../api/ApiContext";
import type { TagCategoryInput } from "../api/client";
import { errorMessage, isApiError } from "../api/errors";
import type { Tag, TagCategory } from "../api/schemas";
import { TextField } from "../components/Field";
import { EmptyState, ErrorState, Notice, Spinner } from "../components/Feedback";
import { TagChip } from "../components/TagChip";
import { useAsync } from "../lib/hooks";

const DEFAULT_COLOR = "#10A5E7";
const APPLIES: { key: "applies_to_cases" | "applies_to_users" | "applies_to_projects"; label: string }[] = [
  { key: "applies_to_cases", label: "Cases" },
  { key: "applies_to_users", label: "Users" },
  { key: "applies_to_projects", label: "Projects" },
];

const emptyCategory = (): TagCategoryInput => ({
  name: "",
  description: "",
  exclusive: true,
  restricted: false,
  applies_to_cases: true,
  applies_to_users: false,
  applies_to_projects: false,
});

/** Swaps a tag with its neighbour and returns the new positions to save. */
export function reorder(tags: Tag[], index: number, direction: -1 | 1): { id: string; position: number }[] {
  const target = index + direction;
  if (target < 0 || target >= tags.length) return [];
  const ordered = [...tags];
  [ordered[index], ordered[target]] = [ordered[target]!, ordered[index]!];
  return ordered.map((t, position) => ({ id: t.id, position })).filter(({ id, position }) => tags.find((t) => t.id === id)?.position !== position);
}

function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      return true;
    } catch (e) {
      setError(isApiError(e) ? (Object.values(e.fieldErrors)[0]?.[0] ?? errorMessage(e)) : errorMessage(e));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

/** How a step's "needs an Admin" setting shows: not at all (free tags and
 * non-workflow categories), as a fixed tick (a workflow's last active step,
 * which always needs an Admin), or as a checkbox the Admin can change. */
export type AdminGate = "none" | "final" | "editable";

/** The id of the last active step: the approval, which always needs an Admin. */
export function finalStepId(steps: Tag[]): string | null {
  const active = steps.filter((t) => t.is_active);
  return active.length ? active[active.length - 1]!.id : null;
}

export function gateFor(tag: Tag, isWorkflow: boolean, finalId: string | null): AdminGate {
  if (!isWorkflow) return "none";
  return tag.id === finalId ? "final" : "editable";
}

function AdminGateCheckbox({ tag, gate, busy, onToggle }: { tag: Tag; gate: AdminGate; busy: boolean; onToggle(on: boolean): void }) {
  if (gate === "none") return null;
  const final = gate === "final";
  return (
    <label className="checkbox checkbox--small" title={final ? "The last step is the approval and always needs an Admin." : undefined}>
      <input
        type="checkbox"
        aria-label={`Only Admins move cases to ${tag.name}`}
        checked={final || tag.requires_admin}
        disabled={final || busy}
        onChange={(e) => onToggle(e.target.checked)}
      />
      {final ? "Needs Admin (approval)" : "Needs Admin"}
    </label>
  );
}

function TagRow({ tag, index, siblings, gate = "none", onChanged }: { tag: Tag; index: number; siblings: Tag[]; gate?: AdminGate; onChanged(): void }) {
  const api = useApi();
  const [name, setName] = useState(tag.name);
  const [color, setColor] = useState(tag.color);
  const { busy, error, run } = useAction();
  const dirty = name.trim() !== tag.name || color.toUpperCase() !== tag.color.toUpperCase();

  const save = () => run(() => api.updateTag(tag.id, { name: name.trim(), color })).then((ok) => ok && onChanged());
  const move = (direction: -1 | 1) =>
    run(async () => {
      for (const change of reorder(siblings, index, direction)) await api.updateTag(change.id, { position: change.position });
    }).then((ok) => ok && onChanged());
  const toggleActive = () => run(() => api.updateTag(tag.id, { is_active: !tag.is_active })).then((ok) => ok && onChanged());
  const toggleGate = (on: boolean) => run(() => api.updateTag(tag.id, { requires_admin: on })).then((ok) => ok && onChanged());

  return (
    <li className={tag.is_active ? "tag-row-edit" : "tag-row-edit is-retired"}>
      <TagChip tag={{ ...tag, name: name || tag.name, color }} />
      <label className="visually-hidden" htmlFor={`tag-name-${tag.id}`}>
        Name for {tag.name}
      </label>
      <input id={`tag-name-${tag.id}`} className="input input--small" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
      <label className="visually-hidden" htmlFor={`tag-color-${tag.id}`}>
        Colour for {tag.name}
      </label>
      <input id={`tag-color-${tag.id}`} type="color" value={color} onChange={(e) => setColor(e.target.value.toUpperCase())} />
      <button type="button" className="btn btn--secondary btn--small" disabled={!dirty || busy || !name.trim()} onClick={() => void save()}>
        Save
      </button>
      <button type="button" className="btn btn--link" aria-label={`Move ${tag.name} up`} disabled={busy || index === 0} onClick={() => void move(-1)}>
        ↑
      </button>
      <button type="button" className="btn btn--link" aria-label={`Move ${tag.name} down`} disabled={busy || index === siblings.length - 1} onClick={() => void move(1)}>
        ↓
      </button>
      <AdminGateCheckbox tag={tag} gate={gate} busy={busy} onToggle={(on) => void toggleGate(on)} />
      <button type="button" className="btn btn--link" disabled={busy} onClick={() => void toggleActive()}>
        {tag.is_active ? "Retire" : "Restore"}
      </button>
      {error && (
        <span className="field__error" role="alert">
          {error}
        </span>
      )}
    </li>
  );
}

/** Position after the last existing tag, so new steps are added at the end. */
export function nextPosition(siblings: Tag[]): number {
  return siblings.reduce((max, t) => Math.max(max, t.position + 1), 0);
}

function AddTagForm({
  categoryId,
  label,
  position,
  onAdded,
}: {
  categoryId: string | null;
  label: string;
  position: number;
  onAdded(): void;
}) {
  const api = useApi();
  const [name, setName] = useState("");
  const [color, setColor] = useState(DEFAULT_COLOR);
  const { busy, error, run } = useAction();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!name.trim()) return;
    const ok = await run(() => api.createTag({ name: name.trim(), color, category: categoryId, position }));
    if (ok) {
      setName("");
      onAdded();
    }
  };
  return (
    <form className="inline-form" onSubmit={submit}>
      <TextField label={label} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} error={error ?? undefined} />
      <label className="inline-form__color">
        <span className="visually-hidden">Colour</span>
        <input type="color" value={color} onChange={(e) => setColor(e.target.value.toUpperCase())} />
      </label>
      <button type="submit" className="btn btn--secondary" disabled={busy || !name.trim()}>
        Add
      </button>
    </form>
  );
}

function CategorySettings({ category, onChanged }: { category: TagCategory; onChanged(): void }) {
  const api = useApi();
  const [name, setName] = useState(category.name);
  const { busy, error, run } = useAction();
  const patch = (p: Partial<TagCategoryInput>) => run(() => api.updateCategory(category.id, p)).then((ok) => ok && onChanged());
  return (
    <div className="category-settings">
      <div className="inline-form">
        <TextField label="Category name" value={name} maxLength={60} onChange={(e) => setName(e.target.value)} />
        <button type="button" className="btn btn--secondary" disabled={busy || !name.trim() || name.trim() === category.name} onClick={() => void patch({ name: name.trim() })}>
          Rename
        </button>
      </div>
      <div className="checkbox-row">
        <label className="checkbox">
          <input type="checkbox" checked={category.exclusive} disabled={busy} onChange={(e) => void patch({ exclusive: e.target.checked })} />
          Review workflow (one step at a time)
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={category.restricted} disabled={busy} onChange={(e) => void patch({ restricted: e.target.checked })} />
          Only Admins can apply
        </label>
        {APPLIES.map(({ key, label }) => (
          <label key={key} className="checkbox">
            <input type="checkbox" checked={category[key]} disabled={busy} onChange={(e) => void patch({ [key]: e.target.checked })} />
            {label}
          </label>
        ))}
      </div>
      {error && <Notice kind="error">{error}</Notice>}
    </div>
  );
}

function NewCategoryForm({ onCreated }: { onCreated(): void }) {
  const api = useApi();
  const [input, setInput] = useState<TagCategoryInput>(emptyCategory);
  const { busy, error, run } = useAction();
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!input.name.trim()) return;
    const ok = await run(() => api.createCategory({ ...input, name: input.name.trim() }));
    if (ok) {
      setInput(emptyCategory());
      onCreated();
    }
  };
  return (
    <form className="card form" onSubmit={submit}>
      <h2>New category or review workflow</h2>
      {error && <Notice kind="error">{error}</Notice>}
      <TextField label="Name" hint='For example "Review" or "Specialty"' value={input.name} maxLength={60} onChange={(e) => setInput({ ...input, name: e.target.value })} required />
      <div className="checkbox-row">
        <label className="checkbox">
          <input type="checkbox" checked={input.exclusive} onChange={(e) => setInput({ ...input, exclusive: e.target.checked })} />
          Review workflow (one step at a time)
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={input.restricted} onChange={(e) => setInput({ ...input, restricted: e.target.checked })} />
          Only Admins can apply
        </label>
        {APPLIES.map(({ key, label }) => (
          <label key={key} className="checkbox">
            <input type="checkbox" checked={input[key]} onChange={(e) => setInput({ ...input, [key]: e.target.checked })} />
            {label}
          </label>
        ))}
      </div>
      <div className="form__actions">
        <button type="submit" className="btn btn--primary" disabled={busy || !input.name.trim()}>
          Create
        </button>
      </div>
    </form>
  );
}

export function TagsAdminPage() {
  const api = useApi();
  const { state, reload } = useAsync(() => Promise.all([api.listCategories(), api.searchTags()]), [api]);

  if (state.status === "loading") return <Spinner label="Loading tags" />;
  if (state.status === "error") return <ErrorState error={state.error} message={state.message} onRetry={reload} />;
  const [categories, allTags] = state.data;
  const freeTags = allTags.filter((t) => t.category === null).sort((a, b) => a.position - b.position);

  return (
    <section className="page">
      <header className="page__header">
        <div>
          <p className="eyebrow">Admin</p>
          <h1>Tags &amp; review steps</h1>
        </div>
      </header>
      <p className="lede">
        A review workflow is a category where a record holds one step at a time. Name the steps whatever your team uses and put them in order.
      </p>
      {categories.length === 0 && <EmptyState title="No categories yet" />}
      {categories.map((category) => {
        const steps = [...category.tags].sort((a, b) => a.position - b.position);
        const isWorkflow = category.exclusive && category.applies_to_cases;
        const finalId = finalStepId(steps);
        return (
          <section key={category.id} className="card" aria-labelledby={`cat-${category.id}`}>
            <h2 id={`cat-${category.id}`}>
              {category.name} {category.exclusive && <span className="badge">Workflow</span>}
              {category.restricted && <span className="badge badge--muted">Admins only</span>}
            </h2>
            <CategorySettings key={`${category.id}-${category.name}`} category={category} onChanged={reload} />
            <h3>{category.exclusive ? "Steps, in order" : "Tags"}</h3>
            {isWorkflow && (
              <p className="muted small">
                Tick "Needs Admin" on a step that only Admins may move cases into. The last step is the approval and always needs an Admin. You can change these at any time.
              </p>
            )}
            {steps.length ? (
              <ol className="tag-rows">
                {steps.map((tag, i) => (
                  <TagRow
                    key={`${tag.id}-${tag.name}-${tag.color}-${tag.position}`}
                    tag={tag}
                    index={i}
                    siblings={steps}
                    gate={tag.is_active ? gateFor(tag, isWorkflow, finalId) : "none"}
                    onChanged={reload}
                  />
                ))}
              </ol>
            ) : (
              <p className="muted">None yet.</p>
            )}
            <AddTagForm categoryId={category.id} label={category.exclusive ? "New step" : "New tag"} position={nextPosition(steps)} onAdded={reload} />
          </section>
        );
      })}
      <section className="card" aria-labelledby="free-tags">
        <h2 id="free-tags">Free tags</h2>
        <p className="muted">Labels anyone with Creator access can apply, like "Urgent".</p>
        {freeTags.length ? (
          <ol className="tag-rows">
            {freeTags.map((tag, i) => (
              <TagRow key={`${tag.id}-${tag.name}-${tag.color}-${tag.position}`} tag={tag} index={i} siblings={freeTags} onChanged={reload} />
            ))}
          </ol>
        ) : (
          <p className="muted">None yet.</p>
        )}
        <AddTagForm categoryId={null} label="New free tag" position={nextPosition(freeTags)} onAdded={reload} />
      </section>
      <NewCategoryForm onCreated={reload} />
    </section>
  );
}
