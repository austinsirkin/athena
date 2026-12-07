import { describe, expect, it, vi } from "vitest";

import { fetchMeta, isMeta } from "./meta";

const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });

describe("isMeta", () => {
  it("accepts a well-formed payload", () => {
    expect(isMeta({ name: "Athena", version: "0.1.0" })).toBe(true);
  });
  it.each([null, undefined, "x", 1, {}, { name: "A" }, { name: 1, version: "1" }])(
    "rejects %j",
    (value) => {
      expect(isMeta(value)).toBe(false);
    },
  );
});

describe("fetchMeta", () => {
  it("returns the payload on success", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse({ name: "Athena", version: "1" }));
    await expect(fetchMeta(fetchImpl)).resolves.toEqual({
      ok: true,
      value: { name: "Athena", version: "1" },
    });
    expect(fetchImpl).toHaveBeenCalledWith("/api/v1/meta", expect.any(Object));
  });

  it("reports network failures", async () => {
    const fetchImpl = vi.fn().mockRejectedValue(new TypeError("offline"));
    await expect(fetchMeta(fetchImpl)).resolves.toEqual({ ok: false, error: "Network error" });
  });

  it("reports HTTP errors", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse({}, 503));
    await expect(fetchMeta(fetchImpl)).resolves.toEqual({ ok: false, error: "HTTP 503" });
  });

  it("reports invalid JSON", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(new Response("not json", { status: 200 }));
    await expect(fetchMeta(fetchImpl)).resolves.toEqual({ ok: false, error: "Invalid JSON" });
  });

  it("reports unexpected shapes", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(jsonResponse({ name: "Athena" }));
    await expect(fetchMeta(fetchImpl)).resolves.toEqual({
      ok: false,
      error: "Unexpected response",
    });
  });
});
