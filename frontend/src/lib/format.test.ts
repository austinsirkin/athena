import { describe, expect, it } from "vitest";

import { displayValue, formatDateTime, initials } from "./format";

describe("format helpers", () => {
  it("makes initials", () => {
    expect(initials("ada lovelace")).toBe("AL");
    expect(initials("Cher")).toBe("C");
    expect(initials("  ")).toBe("?");
    expect(initials("Mary Ann Smith")).toBe("MS");
  });
  it("formats valid dates and tolerates invalid ones", () => {
    expect(formatDateTime("2026-03-04T05:06:00Z", "en-US")).toMatch(/2026/);
    expect(formatDateTime("nonsense")).toBe("nonsense");
    expect(formatDateTime("")).toBe("—");
  });
  it("displays any change value safely", () => {
    expect(displayValue(null)).toBe("—");
    expect(displayValue(true)).toBe("Yes");
    expect(displayValue(["a", "b"])).toBe("a, b");
    expect(displayValue({ id: "P1", name: "Cardio" })).toBe("Cardio");
    expect(displayValue(3)).toBe("3");
  });
});
