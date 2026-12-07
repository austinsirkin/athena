import type { AttributeDefinition, Attributes, AttributeValue } from "../api/schemas";
import { SelectField, TextArea, TextField } from "./Field";

/** Converts an input's string value to the typed value the API expects. */
export function coerceAttribute(def: AttributeDefinition, raw: string | boolean): AttributeValue {
  if (def.data_type === "boolean") return typeof raw === "boolean" ? raw : raw === "true";
  const text = String(raw);
  if (text.trim() === "") return null;
  // Numbers stay exact decimal strings, as the API returns them; invalid
  // text is kept so validation can explain the problem.
  if (def.data_type === "number") return text.trim();
  return text;
}

function inputValue(value: AttributeValue | undefined): string {
  if (value === null || value === undefined) return "";
  return String(value);
}

/** Client-side check for one custom field; the server re-checks. */
export function validateAttribute(def: AttributeDefinition, value: AttributeValue | undefined): string | undefined {
  const empty = value === null || value === undefined || value === "";
  if (empty) return def.is_required ? "This field is required." : undefined;
  if (def.data_type === "number" && (typeof value === "boolean" || !Number.isFinite(Number(value)))) return "Enter a number.";
  if (def.data_type === "choice" && !def.choices.includes(String(value))) return "Choose one of the options.";
  if (def.data_type === "date" && !/^\d{4}-\d{2}-\d{2}$/.test(String(value))) return "Enter a date.";
  if (def.data_type === "text" && String(value).length > 500) return "Use at most 500 characters.";
  return undefined;
}

export function validateAttributes(defs: AttributeDefinition[], values: Attributes): Record<string, string> {
  const errors: Record<string, string> = {};
  for (const def of defs) {
    if (!def.is_active) continue;
    const message = validateAttribute(def, values[def.key]);
    if (message) errors[`attributes.${def.key}`] = message;
  }
  return errors;
}

export function AttributeFields({
  definitions,
  values,
  onChange,
  errors,
}: {
  definitions: AttributeDefinition[];
  values: Attributes;
  onChange(key: string, value: AttributeValue): void;
  errors: Record<string, string | undefined>;
}) {
  const active = definitions.filter((d) => d.is_active).sort((a, b) => a.position - b.position);
  if (!active.length) return null;
  return (
    <fieldset className="attribute-fields">
      <legend>Custom fields</legend>
      {active.map((def) => {
        const common = {
          label: def.label,
          hint: def.help_text || undefined,
          required: def.is_required,
          error: errors[`attributes.${def.key}`],
        };
        const value = values[def.key];
        switch (def.data_type) {
          case "long_text":
            return <TextArea key={def.id} {...common} value={inputValue(value)} onChange={(e) => onChange(def.key, coerceAttribute(def, e.target.value))} />;
          case "boolean":
            return (
              <label key={def.id} className="checkbox">
                <input type="checkbox" checked={value === true} onChange={(e) => onChange(def.key, e.target.checked)} />
                {def.label}
              </label>
            );
          case "choice":
            return (
              <SelectField key={def.id} {...common} value={inputValue(value)} onChange={(e) => onChange(def.key, coerceAttribute(def, e.target.value))}>
                <option value="">Not set</option>
                {def.choices.map((o) => (
                  <option key={o} value={o}>
                    {o}
                  </option>
                ))}
              </SelectField>
            );
          default: {
            const type = def.data_type === "number" ? "number" : def.data_type === "date" ? "date" : def.data_type === "datetime" ? "datetime-local" : "text";
            return (
              <TextField
                key={def.id}
                {...common}
                type={type}
                value={inputValue(value)}
                maxLength={def.data_type === "text" ? 500 : undefined}
                onChange={(e) => onChange(def.key, coerceAttribute(def, e.target.value))}
              />
            );
          }
        }
      })}
    </fieldset>
  );
}

export function AttributeList({ definitions, values }: { definitions: AttributeDefinition[]; values: Attributes }) {
  const shown = definitions.filter((d) => d.is_active || values[d.key] != null);
  if (!shown.length) return null;
  return (
    <dl className="details">
      {shown.map((def) => {
        const value = values[def.key];
        const text = value === null || value === undefined || value === "" ? "—" : typeof value === "boolean" ? (value ? "Yes" : "No") : String(value);
        return (
          <div key={def.id}>
            <dt>{def.label}</dt>
            <dd>{text}</dd>
          </div>
        );
      })}
    </dl>
  );
}
