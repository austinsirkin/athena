import { describe, expect, it } from "vitest";

import { validateEmail, validateLoginPassword, validateName, validatePassword } from "./validation";

describe("validateEmail", () => {
  it.each(["a@b.co", "first.last+tag@sub.example.org", "  padded@example.com  "])("accepts %j", (email) => {
    expect(validateEmail(email)).toBeUndefined();
  });

  it.each([
    "",
    "   ",
    "plain",
    "a@b",
    "a@b.c",
    "a@@b.com",
    "a b@c.com",
    "<script>@x.com",
    "a@b.com<script>",
    "' OR 1=1 --@x.com",
    "a@b.com\u0000",
    "a‮@b.com",
    ".a@b.com",
    "a.@b.com",
    "a..b@c.com",
    `${"a".repeat(65)}@b.com`,
    `a@${"b".repeat(250)}.com`,
  ])("rejects %j", (email) => {
    expect(validateEmail(email)).toBeTruthy();
  });
});

describe("validatePassword", () => {
  it("accepts a long, varied password", () => {
    expect(validatePassword("correct horse battery")).toBeUndefined();
  });
  it.each([
    ["", "Enter a password."],
    ["short", "at least 12"],
    ["123456789012", "letters"],
    ["aaaaaaaaaaaa", "repetitive"],
    ["x".repeat(129), "at most"],
    ["valid-but-\u0000-null", "control"],
  ])("rejects %j", (password, message) => {
    expect(validatePassword(password)).toContain(message);
  });
  it("rejects passwords containing the email name", () => {
    expect(validatePassword("jordan-is-great-2026", { email: "jordan@example.com" })).toMatch(/email/);
  });
});

describe("validateLoginPassword", () => {
  it("only checks presence and length", () => {
    expect(validateLoginPassword("x")).toBeUndefined();
    expect(validateLoginPassword("")).toBeTruthy();
    expect(validateLoginPassword("x".repeat(129))).toBeTruthy();
  });
});

describe("validateName", () => {
  it.each(["Ada Lovelace", "José Núñez", "李小龙"])("accepts %j", (name) => {
    expect(validateName(name)).toBeUndefined();
  });
  it.each(["", "   ", "<b>x</b>", "a\u0007b", "n".repeat(151)])("rejects %j", (name) => {
    expect(validateName(name)).toBeTruthy();
  });
});
