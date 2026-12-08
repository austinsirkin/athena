import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { AttributeDefinition, Tag, TagCategory } from "../api/schemas";
import { coerceAttribute, validateAttribute } from "./AttributeFields";
import { ConfirmButton } from "./ConfirmButton";
import { TagChip, readableTextColor } from "./TagChip";
import { TagPicker } from "./TagPicker";

const def = (over: Partial<AttributeDefinition>): AttributeDefinition => ({
  id: "A1",
  entity_type: "case",
  key: "k",
  label: "K",
  help_text: "",
  data_type: "text",
  choices: [],
  is_required: false,
  is_active: true,
  position: 0,
  ...over,
});

describe("readableTextColor", () => {
  it.each([
    ["#FFFFFF", "#000000"],
    ["#00244A", "#FFFFFF"],
    ["#10A5E7", "#000000"],
    ["not-a-colour", "#000000"],
  ])("%s -> %s", (bg, fg) => {
    expect(readableTextColor(bg)).toBe(fg);
  });
});

describe("TagChip", () => {
  it("renders tag text as text, never HTML", () => {
    const tag: Tag = { id: "T1", name: "<img src=x onerror=alert(1)>", color: "#FFFFFF", description: "", position: 0, is_active: true, requires_admin: false, category: null };
    const { container } = render(<TagChip tag={tag} />);
    expect(container.querySelector("img")).toBeNull();
    expect(screen.getByText(tag.name)).toBeInTheDocument();
  });
});

describe("custom field helpers", () => {
  it("coerces values by type", () => {
    expect(coerceAttribute(def({ data_type: "number" }), " 4.50 ")).toBe("4.50");
    expect(coerceAttribute(def({ data_type: "number" }), "")).toBeNull();
    expect(coerceAttribute(def({ data_type: "number" }), "abc")).toBe("abc");
    expect(coerceAttribute(def({ data_type: "boolean" }), true)).toBe(true);
    expect(coerceAttribute(def({ data_type: "text" }), "  ")).toBeNull();
  });

  it("validates values by type and requirement", () => {
    expect(validateAttribute(def({ is_required: true }), null)).toMatch(/required/);
    expect(validateAttribute(def({}), null)).toBeUndefined();
    expect(validateAttribute(def({ data_type: "number" }), "abc")).toMatch(/number/);
    expect(validateAttribute(def({ data_type: "number" }), "1.50")).toBeUndefined();
    expect(validateAttribute(def({ data_type: "choice", choices: ["A"] }), "B")).toMatch(/options/);
    expect(validateAttribute(def({ data_type: "date" }), "03/04/2026")).toMatch(/date/);
    expect(validateAttribute(def({ data_type: "text" }), "x".repeat(501))).toMatch(/500/);
  });
});

describe("TagPicker", () => {
  const step = (id: string, name: string, position: number): Tag => ({
    id,
    name,
    color: "#10A5E7",
    description: "",
    position,
    is_active: true,
    requires_admin: false,
    category: { id: "G1", name: "Review", exclusive: true },
  });
  const review: TagCategory = {
    id: "G1",
    name: "Review",
    description: "",
    exclusive: true,
    restricted: false,
    applies_to_cases: true,
    applies_to_users: false,
    applies_to_projects: false,
    position: 0,
    tags: [step("T1", "Triage", 0), step("T2", "Approved", 1)],
  };
  const urgent: Tag = { id: "T9", name: "Urgent", color: "#C2412D", description: "", position: 0, is_active: true, requires_admin: false, category: null };

  it("allows only one step of an exclusive category", async () => {
    const onChange = vi.fn();
    render(<TagPicker entity="case" tags={[...review.tags, urgent]} categories={[review]} value={["T1", "T9"]} onChange={onChange} isAdmin={false} />);
    await userEvent.selectOptions(screen.getByLabelText("Review"), "T2");
    expect(onChange).toHaveBeenCalledWith(["T9", "T2"]);
  });

  it("toggles free tags", async () => {
    const onChange = vi.fn();
    render(<TagPicker entity="case" tags={[urgent]} categories={[]} value={[]} onChange={onChange} isAdmin={false} />);
    await userEvent.click(screen.getByRole("checkbox"));
    expect(onChange).toHaveBeenCalledWith(["T9"]);
  });

  it("hides restricted categories from non-admins but shows what is already set", () => {
    const restricted = { ...review, restricted: true };
    render(<TagPicker entity="case" tags={review.tags} categories={[restricted]} value={["T1"]} onChange={() => {}} isAdmin={false} />);
    expect(screen.queryByLabelText("Review")).toBeNull();
    expect(screen.getByText(/Set by an Admin: Triage/)).toBeInTheDocument();
  });

  it("hides categories that don't apply to the record type", () => {
    render(<TagPicker entity="user" tags={review.tags} categories={[review]} value={[]} onChange={() => {}} isAdmin />);
    expect(screen.queryByLabelText("Review")).toBeNull();
  });
});

describe("ConfirmButton", () => {
  it("asks before acting and can be cancelled", async () => {
    const onConfirm = vi.fn();
    render(<ConfirmButton label="Delete" confirmLabel="Delete case" prompt="Sure?" onConfirm={onConfirm} />);
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(onConfirm).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete case" }));
    expect(onConfirm).toHaveBeenCalledTimes(1);
  });
});
