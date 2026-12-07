import { describe, expect, it } from "vitest";

import type { AuditEvent } from "../api/schemas";
import { changeLines, describeAction, describeChanges } from "./history";

const event = (over: Partial<AuditEvent>): AuditEvent => ({ action: "updated", actor: null, occurred_at: "x", version: 1, changes: {}, ...over });

describe("history formatting", () => {
  it("formats plain and nested diffs from the API", () => {
    expect(
      describeChanges({
        title: { from: "A", to: "B" },
        attributes: { dose_mg: { from: null, to: "2.50" } },
      }),
    ).toEqual([
      { field: "title", text: "A → B" },
      { field: "attributes.dose_mg", text: "— → 2.50" },
    ]);
  });

  it("summarises tag events without a diff list", () => {
    const tagged = event({ action: "tagged", changes: { name: "Clinical review", tag: "T1" } });
    expect(describeAction(tagged)).toBe("added tag Clinical review");
    expect(changeLines(tagged)).toEqual([]);
    expect(describeAction(event({ action: "untagged", changes: { name: "Triage" } }))).toBe("removed tag Triage");
  });

  it("tolerates unknown shapes", () => {
    expect(describeAction(event({ action: "role_changed" }))).toBe("role changed");
    expect(describeChanges({ weird: [1, 2], other: "x" })).toEqual([
      { field: "weird", text: "1, 2" },
      { field: "other", text: "x" },
    ]);
  });
});
