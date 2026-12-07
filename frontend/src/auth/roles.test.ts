import { describe, expect, it } from "vitest";

import type { Role } from "../api/schemas";
import { safeNextPath } from "./guards";
import { canCreateCases, hasRole, isAdmin } from "./roles";

describe("roles", () => {
  it.each<[Role, boolean, boolean]>([
    ["reader", false, false],
    ["creator", true, false],
    ["admin", true, true],
  ])("%s: create=%s admin=%s", (role, create, admin) => {
    expect(canCreateCases(role)).toBe(create);
    expect(isAdmin(role)).toBe(admin);
  });

  it("gives nothing to missing or unknown roles", () => {
    expect(hasRole(null, "reader")).toBe(false);
    expect(hasRole(undefined, "reader")).toBe(false);
    expect(hasRole("superuser" as Role, "reader")).toBe(false);
  });
});

describe("safeNextPath", () => {
  it.each([
    [null, "/"],
    ["", "/"],
    ["/cases/C1", "/cases/C1"],
    ["https://evil.example", "/"],
    ["//evil.example", "/"],
    ["/\\evil.example", "/"],
    ["javascript:alert(1)", "/"],
  ])("%j -> %j", (input, expected) => {
    expect(safeNextPath(input)).toBe(expected);
  });
});
