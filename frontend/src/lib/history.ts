import type { AuditEvent } from "../api/schemas";
import { displayValue } from "./format";

export interface ChangeLine {
  field: string;
  text: string;
}

const isDiff = (v: unknown): v is { from: unknown; to: unknown } =>
  typeof v === "object" && v !== null && "from" in v && "to" in v;

/** One readable line per changed field, whatever shape the event has. */
export function describeChanges(changes: Record<string, unknown>): ChangeLine[] {
  const lines: ChangeLine[] = [];
  for (const [field, value] of Object.entries(changes)) {
    if (isDiff(value)) {
      lines.push({ field, text: `${displayValue(value.from)} → ${displayValue(value.to)}` });
    } else if (typeof value === "object" && value !== null && !Array.isArray(value) && Object.values(value).every(isDiff)) {
      for (const [key, diff] of Object.entries(value as Record<string, { from: unknown; to: unknown }>)) {
        lines.push({ field: `${field}.${key}`, text: `${displayValue(diff.from)} → ${displayValue(diff.to)}` });
      }
    } else {
      lines.push({ field, text: displayValue(value) });
    }
  }
  return lines;
}

/** Short summary of an event, e.g. "added tag Clinical review". */
export function describeAction(event: AuditEvent): string {
  const name = typeof event.changes.name === "string" ? event.changes.name : null;
  if (event.action === "tagged" && name) return `added tag ${name}`;
  if (event.action === "untagged" && name) return `removed tag ${name}`;
  if (event.action === "attribute_cleared" && typeof event.changes.field_removed === "string")
    return `custom field ${event.changes.field_removed} removed`;
  return event.action.replace(/_/g, " ");
}

/** Lines to show under an event; tag events are fully described by their summary. */
export function changeLines(event: AuditEvent): ChangeLine[] {
  if ((event.action === "tagged" || event.action === "untagged") && typeof event.changes.name === "string") return [];
  if (event.action === "attribute_cleared" && typeof event.changes.field_removed === "string") {
    const { field_removed: _removed, ...rest } = event.changes;
    return describeChanges(rest);
  }
  return describeChanges(event.changes);
}
