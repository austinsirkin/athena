/** Admin CMS for custom fields on cases, users and projects. */
import { useState, type FormEvent } from "react";

import { useApi } from "../api/ApiContext";
import type { AttributeInput } from "../api/client";
import { errorMessage, isApiError } from "../api/errors";
import { DATA_TYPES, ENTITY_TYPES, type AttributeDefinition, type DataType, type EntityType } from "../api/schemas";
import { SelectField, TextField } from "../components/Field";
import { EmptyState, ErrorState, Notice, Spinner } from "../components/Feedback";
import { useAsync } from "../lib/hooks";

export const DATA_TYPE_LABELS: Record<DataType, string> = {
  text: "Short text",
  long_text: "Long text",
  number: "Number",
  boolean: "Yes / no",
  date: "Date",
  datetime: "Date and time",
  choice: "Choice list",
};
const ENTITY_LABELS: Record<EntityType, string> = { case: "Cases", user: "Users", project: "Projects" };

/** Turns a label into a valid field key: "Due date" → "due_date". */
export function keyFromLabel(label: string): string {
  const key = label
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "_")
    .replace(/^_+|_+$/g, "")
    .replace(/^(\d)/, "f_$1")
    .slice(0, 50);
  return key;
}

export function parseChoices(text: string): string[] {
  return [...new Set(text.split(/\r?\n|,/).map((c) => c.trim()).filter(Boolean))];
}

function firstFieldError(e: unknown): string {
  if (isApiError(e)) return Object.values(e.fieldErrors)[0]?.[0] ?? errorMessage(e);
  return errorMessage(e);
}

const RECORD_NOUN: Record<EntityType, [string, string]> = { case: ["case", "cases"], user: ["person", "people"], project: ["project", "projects"] };

export function countOf(n: number, entity: EntityType): string {
  const [one, many] = RECORD_NOUN[entity];
  return `${n} ${n === 1 ? one : many}`;
}

/**
 * Remove a custom field. The Admin is always asked first; when records hold
 * values the question says how many, and confirming deletes those values too
 * (each record's history keeps what was there). The count goes to the API,
 * which refuses if it changed meanwhile, so nobody deletes more than they saw.
 */
function RemoveField({ def, disabled, onRemoved }: { def: AttributeDefinition; disabled: boolean; onRemoved(message: string): void }) {
  const api = useApi();
  const [usage, setUsage] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const ask = async () => {
    setBusy(true);
    setError(null);
    try {
      setUsage(await api.attributeUsage(def.id));
    } catch (e) {
      setError(errorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const confirm = async () => {
    if (usage === null) return;
    setBusy(true);
    setError(null);
    try {
      const deleted = await api.removeAttribute(def.id, usage);
      onRemoved(deleted ? `Removed "${def.label}" and its values on ${countOf(deleted, def.entity_type)}.` : `Removed "${def.label}".`);
    } catch (e) {
      if (isApiError(e) && e.code === "field_in_use") {
        // Someone filled it in since we asked: show the new number and ask again.
        await ask();
        setError(`The number changed while you were deciding. ${e.message}`);
      } else setError(errorMessage(e));
      setBusy(false);
    }
  };

  if (usage === null) {
    return (
      <span className="remove-field">
        <button type="button" className="btn btn--danger btn--small" disabled={disabled || busy} onClick={() => void ask()}>
          {busy ? "Checking…" : "Remove"}
        </button>
        {error && <span className="field__error">{error}</span>}
      </span>
    );
  }
  return (
    <div className="confirm remove-field" role="group" aria-label={`Remove ${def.label}`}>
      {usage ? (
        <p className="confirm__prompt" role="alert">
          <strong>
            {countOf(usage, def.entity_type)} {usage === 1 ? "has" : "have"} a value for "{def.label}".
          </strong>{" "}
          Removing the field deletes {usage === 1 ? "that value" : "those values"} for good; each record's history keeps a note of what it was. To hide the
          field but keep the values, untick Active instead.
        </p>
      ) : (
        <span className="confirm__prompt">Remove "{def.label}"? No records use it.</span>
      )}
      {error && <span className="field__error">{error}</span>}
      <button type="button" className="btn btn--danger btn--small" onClick={() => void confirm()} disabled={busy}>
        {busy ? "Removing…" : usage ? `Delete field and ${usage === 1 ? "1 value" : `${usage} values`}` : "Remove field"}
      </button>
      <button type="button" className="btn btn--secondary btn--small" onClick={() => (setUsage(null), setError(null))} disabled={busy}>
        Cancel
      </button>
    </div>
  );
}

function FieldRow({ def, onChanged, onRemoved }: { def: AttributeDefinition; onChanged(): void; onRemoved(message: string): void }) {
  const api = useApi();
  const [label, setLabel] = useState(def.label);
  const [choices, setChoices] = useState(def.choices.join("\n"));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const patch = async (p: Parameters<typeof api.updateAttribute>[1]) => {
    setBusy(true);
    setError(null);
    try {
      await api.updateAttribute(def.id, p);
      onChanged();
    } catch (e) {
      setError(firstFieldError(e));
    } finally {
      setBusy(false);
    }
  };

  const dirty = label.trim() !== def.label || (def.data_type === "choice" && parseChoices(choices).join("\n") !== def.choices.join("\n"));

  return (
    <li className={def.is_active ? "field-row" : "field-row is-retired"}>
      <div className="field-row__meta">
        <span className="mono">{def.key}</span>
        <span className="badge badge--muted">{DATA_TYPE_LABELS[def.data_type]}</span>
        {!def.is_active && <span className="badge badge--muted">Retired</span>}
      </div>
      <TextField label="Label" value={label} maxLength={100} onChange={(e) => setLabel(e.target.value)} />
      {def.data_type === "choice" && (
        <div className="field">
          <label className="field__label" htmlFor={`choices-${def.id}`}>
            Options (one per line)
          </label>
          <textarea id={`choices-${def.id}`} className="input" rows={3} value={choices} onChange={(e) => setChoices(e.target.value)} />
        </div>
      )}
      <div className="checkbox-row">
        <label className="checkbox">
          <input type="checkbox" checked={def.is_required} disabled={busy} onChange={(e) => void patch({ is_required: e.target.checked })} />
          Required
        </label>
        <label className="checkbox">
          <input type="checkbox" checked={def.is_active} disabled={busy} onChange={(e) => void patch({ is_active: e.target.checked })} />
          Active
        </label>
        <button
          type="button"
          className="btn btn--secondary btn--small"
          disabled={busy || !dirty || !label.trim()}
          onClick={() => void patch({ label: label.trim(), ...(def.data_type === "choice" ? { choices: parseChoices(choices) } : {}) })}
        >
          Save
        </button>
        <span className="field-row__spacer" />
        <RemoveField def={def} disabled={busy} onRemoved={onRemoved} />
      </div>
      {error && <Notice kind="error">{error}</Notice>}
    </li>
  );
}

const emptyField = (entity: EntityType): AttributeInput => ({
  entity_type: entity,
  key: "",
  label: "",
  data_type: "text",
  choices: [],
  is_required: false,
  help_text: "",
});

function NewFieldForm({ entity, onCreated }: { entity: EntityType; onCreated(): void }) {
  const api = useApi();
  const [input, setInput] = useState<AttributeInput>(() => emptyField(entity));
  const [choicesText, setChoicesText] = useState("");
  const [keyTouched, setKeyTouched] = useState(false);
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const payload: AttributeInput = {
      ...input,
      entity_type: entity,
      label: input.label.trim(),
      key: input.key || keyFromLabel(input.label),
      choices: input.data_type === "choice" ? parseChoices(choicesText) : [],
    };
    const clientErrors: Record<string, string> = {};
    if (!payload.label) clientErrors.label = "Enter a label.";
    if (!/^[a-z][a-z0-9_]{0,49}$/.test(payload.key)) clientErrors.key = "Use lowercase letters, numbers and underscores, starting with a letter.";
    if (payload.data_type === "choice" && !payload.choices.length) clientErrors.choices = "Add at least one option.";
    setErrors(clientErrors);
    setFormError(null);
    if (Object.keys(clientErrors).length) return;
    setBusy(true);
    try {
      await api.createAttribute(payload);
      setInput(emptyField(entity));
      setChoicesText("");
      setKeyTouched(false);
      onCreated();
    } catch (err) {
      const fieldErrors: Record<string, string> = {};
      if (isApiError(err)) for (const [k, v] of Object.entries(err.fieldErrors)) if (v[0]) fieldErrors[k] = v[0];
      setErrors(fieldErrors);
      setFormError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="form new-field" onSubmit={submit} noValidate>
      <h3>Add a field</h3>
      {formError && <Notice kind="error" focusOnShow>{formError}</Notice>}
      <div className="form__row">
        <TextField
          label="Label"
          value={input.label}
          maxLength={100}
          onChange={(e) => setInput({ ...input, label: e.target.value, key: keyTouched ? input.key : keyFromLabel(e.target.value) })}
          error={errors.label}
          required
        />
        <TextField
          label="Key"
          hint="Permanent. Used by the API."
          value={input.key}
          maxLength={50}
          onChange={(e) => {
            setKeyTouched(true);
            setInput({ ...input, key: e.target.value });
          }}
          error={errors.key}
          required
        />
        <SelectField label="Type" value={input.data_type} onChange={(e) => setInput({ ...input, data_type: e.target.value as DataType })}>
          {DATA_TYPES.map((t) => (
            <option key={t} value={t}>
              {DATA_TYPE_LABELS[t]}
            </option>
          ))}
        </SelectField>
      </div>
      {input.data_type === "choice" && (
        <div className={errors.choices ? "field field--invalid" : "field"}>
          <label className="field__label" htmlFor={`new-choices-${entity}`}>
            Options (one per line)
          </label>
          <textarea id={`new-choices-${entity}`} className="input" rows={3} value={choicesText} onChange={(e) => setChoicesText(e.target.value)} />
          {errors.choices && <p className="field__error">{errors.choices}</p>}
        </div>
      )}
      <label className="checkbox">
        <input type="checkbox" checked={input.is_required} onChange={(e) => setInput({ ...input, is_required: e.target.checked })} />
        Required
      </label>
      <div className="form__actions">
        <button type="submit" className="btn btn--primary" disabled={busy}>
          {busy ? "Adding…" : "Add field"}
        </button>
      </div>
    </form>
  );
}

export function FieldsAdminPage() {
  const api = useApi();
  const [entity, setEntity] = useState<EntityType>("case");
  const { state, reload } = useAsync(() => api.listAttributes(entity), [api, entity]);
  const [showRetired, setShowRetired] = useState(false);
  const [removed, setRemoved] = useState<string | null>(null);
  const visible = state.status === "success" ? state.data.filter((d) => showRetired || d.is_active) : [];
  const retiredCount = state.status === "success" ? state.data.filter((d) => !d.is_active).length : 0;
  return (
    <section className="page">
      <header className="page__header">
        <div>
          <p className="eyebrow">Admin</p>
          <h1>Custom fields</h1>
        </div>
      </header>
      <div className="tabs" role="tablist" aria-label="Record type">
        {ENTITY_TYPES.map((e) => (
          <button
            key={e}
            type="button"
            role="tab"
            aria-selected={entity === e}
            className={entity === e ? "tab is-active" : "tab"}
            onClick={() => {
              setEntity(e);
              setRemoved(null);
            }}
          >
            {ENTITY_LABELS[e]}
          </button>
        ))}
      </div>
      <div className="card" role="tabpanel">
        {state.status === "loading" && <Spinner label="Loading fields" />}
        {state.status === "error" && <ErrorState error={state.error} message={state.message} onRetry={reload} />}
        {removed && (
          <Notice kind="success" focusOnShow>
            {removed}
          </Notice>
        )}
        {state.status === "success" && (
          <>
            {visible.length ? (
              <ul className="field-rows">
                {visible.map((def) => (
                  <FieldRow
                    key={`${def.id}-${def.label}-${def.choices.join()}-${def.is_active}`}
                    def={def}
                    onChanged={() => {
                      setRemoved(null);
                      reload();
                    }}
                    onRemoved={(message) => {
                      setRemoved(message);
                      reload();
                    }}
                  />
                ))}
              </ul>
            ) : (
              <EmptyState title={`No custom fields on ${ENTITY_LABELS[entity].toLowerCase()} yet`} />
            )}
            {retiredCount > 0 && (
              <label className="checkbox">
                <input type="checkbox" checked={showRetired} onChange={(e) => setShowRetired(e.target.checked)} />
                Show {retiredCount} retired {retiredCount === 1 ? "field" : "fields"}
              </label>
            )}
          </>
        )}
        <NewFieldForm key={entity} entity={entity} onCreated={reload} />
      </div>
    </section>
  );
}
