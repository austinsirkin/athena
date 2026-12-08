/** The demo data `npm run dev:mock` starts with must obey the same rules as
 * the real API (review order included), or the demo would fail to load. */
import { describe, expect, it } from "vitest";

import { MockApi } from "./MockApi";
import { DEMO_ADMIN_EMAIL, DEMO_PASSWORD, seedDemo } from "./seed";

describe("demo data", () => {
  it("loads, and puts each case at its step through the review order", async () => {
    const api = new MockApi();
    await seedDemo(api);
    await api.login({ email: DEMO_ADMIN_EMAIL, password: DEMO_PASSWORD });
    const cases = await api.latestCases(100);
    expect(cases).toHaveLength(5);
    const step = (title: string) => cases.find((c) => c.title === title)!.tags.find((t) => t.category?.exclusive)?.name;
    expect(step("Statin myopathy risk")).toBe("Approved");
    expect(step("Warfarin dosing review")).toBe("Clinical review");
    expect(step("Clopidogrel response check")).toBe("Triage");
  });
});
