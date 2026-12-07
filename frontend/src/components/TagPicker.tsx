import { useMemo } from "react";

import { categoryAppliesTo, type EntityType, type Tag, type TagCategory } from "../api/schemas";
import { TagChip } from "./TagChip";

interface TagPickerProps {
  entity: EntityType;
  /** All active tags the user may see. */
  tags: Tag[];
  categories: TagCategory[];
  value: string[];
  onChange(ids: string[]): void;
  /** Admins may apply tags from restricted categories. */
  isAdmin: boolean;
  error?: string;
}

/**
 * Exclusive categories (review steps) render as one select each, so only one
 * step can be chosen; other tags render as checkboxes.
 */
export function TagPicker({ entity, tags, categories, value, onChange, isAdmin, error }: TagPickerProps) {
  const selected = useMemo(() => new Set(value), [value]);
  const usable = categories.filter((c) => categoryAppliesTo(c, entity) && (isAdmin || !c.restricted));
  const exclusive = usable.filter((c) => c.exclusive);
  const nonExclusiveCategoryIds = new Set(usable.filter((c) => !c.exclusive).map((c) => c.id));
  const free = tags.filter(
    (t) => t.is_active && (t.category === null || nonExclusiveCategoryIds.has(t.category.id)),
  );
  // Tags already on the record stay visible even if the user can't add them.
  const lockedSelected = tags.filter(
    (t) => selected.has(t.id) && t.category && !usable.some((c) => c.id === t.category!.id),
  );

  const toggle = (id: string) => onChange(selected.has(id) ? value.filter((v) => v !== id) : [...value, id]);

  const setStep = (category: TagCategory, id: string) => {
    const stepIds = new Set(category.tags.map((t) => t.id));
    const rest = value.filter((v) => !stepIds.has(v));
    onChange(id ? [...rest, id] : rest);
  };

  return (
    <fieldset className={error ? "field field--invalid tag-picker" : "field tag-picker"}>
      <legend className="field__label">Tags</legend>
      {exclusive.map((category) => {
        const current = category.tags.find((t) => selected.has(t.id))?.id ?? "";
        const id = `step-${category.id}`;
        return (
          <div key={category.id} className="tag-picker__step">
            <label htmlFor={id}>{category.name}</label>
            <select id={id} className="input" value={current} onChange={(e) => setStep(category, e.target.value)}>
              <option value="">Not set</option>
              {category.tags
                .filter((t) => t.is_active || t.id === current)
                .map((t) => (
                  <option key={t.id} value={t.id}>
                    {t.name}
                  </option>
                ))}
            </select>
          </div>
        );
      })}
      {free.length > 0 && (
        <ul className="tag-picker__options">
          {free.map((tag) => (
            <li key={tag.id}>
              <label className="checkbox">
                <input type="checkbox" checked={selected.has(tag.id)} onChange={() => toggle(tag.id)} />
                <TagChip tag={tag} />
              </label>
            </li>
          ))}
        </ul>
      )}
      {lockedSelected.length > 0 && (
        <p className="field__hint">
          Set by an Admin: {lockedSelected.map((t) => t.name).join(", ")}
        </p>
      )}
      {!exclusive.length && !free.length && <p className="muted">No tags yet.</p>}
      {error && <p className="field__error">{error}</p>}
    </fieldset>
  );
}
