import type { Tag } from "../api/schemas";

/** Picks black or white text for a background colour (WCAG relative luminance). */
export function readableTextColor(hex: string): "#000000" | "#FFFFFF" {
  const match = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!match) return "#000000";
  const n = parseInt(match[1]!, 16);
  const channel = (c: number) => {
    const s = c / 255;
    return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
  };
  const lum = 0.2126 * channel((n >> 16) & 255) + 0.7152 * channel((n >> 8) & 255) + 0.0722 * channel(n & 255);
  // Contrast against black vs white; choose the larger.
  return (lum + 0.05) / 0.05 >= 1.05 / (lum + 0.05) ? "#000000" : "#FFFFFF";
}

export function TagChip({ tag, onRemove }: { tag: Tag; onRemove?: () => void }) {
  const bg = /^#[0-9a-f]{6}$/i.test(tag.color) ? tag.color : "#D9DEE4";
  const label = tag.category ? `${tag.category.name}: ${tag.name}` : tag.name;
  return (
    <span className="tag" style={{ background: bg, color: readableTextColor(bg) }} title={tag.description || label}>
      {tag.category && <span className="tag__category">{tag.category.name}</span>}
      {tag.name}
      {onRemove && (
        <button type="button" className="tag__remove" onClick={onRemove} aria-label={`Remove ${label}`}>
          ×
        </button>
      )}
    </span>
  );
}

export function TagList({ tags }: { tags: Tag[] }) {
  if (!tags.length) return <span className="muted">No tags</span>;
  return (
    <ul className="tag-list" aria-label="Tags">
      {tags.map((tag) => (
        <li key={tag.id}>
          <TagChip tag={tag} />
        </li>
      ))}
    </ul>
  );
}
