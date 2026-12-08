import { describe, expect, it, vi } from "vitest";

import { ApiError } from "./errors";
import { HttpApi, buildUrl, idSegment, readCookie } from "./http";

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const me = { id: "U0000000001", email: "a@b.co", name: "A", bio: "", role: "admin", date_joined: "2026-01-01T00:00:00Z", has_avatar: false, avatar_version: null };
const tag = { id: "T0000000001", name: "Urgent", color: "#FF0000", description: "", position: 0, is_active: true, requires_admin: false, category: null };
const caseBody = {
  id: "C0000000001",
  title: "T",
  description: "",
  project: null,
  assignee: null,
  created_by: { id: "U0000000001", name: "A" },
  updated_by: { id: "U0000000001", name: "A" },
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
  version: 3,
  tags: [tag],
  attributes: { priority: "High", score: "1.50" },
  permissions: { can_edit: true, can_delete: false },
};

function client(responses: Response[], cookie = "csrftoken=tok123") {
  const fetchImpl = vi.fn<typeof fetch>();
  for (const r of responses) fetchImpl.mockResolvedValueOnce(r);
  const api = new HttpApi({ fetchImpl, cookies: () => cookie });
  return { api, fetchImpl };
}

describe("helpers", () => {
  it("builds URLs, skipping empty values and repeating arrays", () => {
    expect(buildUrl("cases", { q: "a b", tag: ["T1", "T2"], project: "", assignee: undefined, limit: 5 })).toBe(
      "/api/v1/cases?q=a+b&tag=T1&tag=T2&limit=5",
    );
    expect(buildUrl("auth/me")).toBe("/api/v1/auth/me");
  });

  it("reads cookies by exact name", () => {
    expect(readCookie("csrftoken", "a=1; csrftoken=x%3Dy; b=2")).toBe("x=y");
    expect(readCookie("csrftoken", "xcsrftoken=1")).toBeNull();
    expect(readCookie("csrftoken", "")).toBeNull();
  });

  it.each(["../admin", "C1/2", "", "a?b", "C 1"])("refuses path-like id %j", (id) => {
    expect(() => idSegment(id)).toThrow(ApiError);
  });
});

describe("HttpApi", () => {
  it("parses and validates a case, keeping decimal strings", async () => {
    const { api, fetchImpl } = client([json(caseBody)]);
    const c = await api.getCase("C0000000001");
    expect(c.attributes.score).toBe("1.50");
    expect(c.permissions).toEqual({ can_edit: true, can_delete: false });
    expect(fetchImpl).toHaveBeenCalledWith("/api/v1/cases/C0000000001", expect.objectContaining({ method: "GET", credentials: "same-origin" }));
  });

  it("sends the CSRF token on unsafe requests", async () => {
    const { api, fetchImpl } = client([json(me)]);
    await api.login({ email: "a@b.co", password: "pw" });
    const init = fetchImpl.mock.calls[0]![1]!;
    expect((init.headers as Record<string, string>)["X-CSRFToken"]).toBe("tok123");
    expect(init.body).toBe(JSON.stringify({ email: "a@b.co", password: "pw" }));
  });

  it("fetches a CSRF cookie first when none is set", async () => {
    let cookie = "";
    const fetchImpl = vi.fn<typeof fetch>(async (url) => {
      if (String(url).endsWith("auth/csrf")) {
        cookie = "csrftoken=fresh";
        return json({ csrf_token: "fresh" });
      }
      return new Response(null, { status: 204 });
    });
    const api = new HttpApi({ fetchImpl, cookies: () => cookie });
    await api.logout();
    expect(fetchImpl).toHaveBeenCalledTimes(2);
    expect((fetchImpl.mock.calls[1]![1]!.headers as Record<string, string>)["X-CSRFToken"]).toBe("fresh");
  });

  it("maps 400 field errors", async () => {
    const { api } = client([json({ code: "invalid", message: "Check the form.", field_errors: { title: ["Required."], email: "Bad." } }, 400)]);
    const error = await api.createCase({ title: "", description: "", project: null, assignee: null, tags: [], attributes: {} }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ kind: "validation", message: "Check the form.", fieldErrors: { title: ["Required."], email: ["Bad."] } });
  });

  it.each([
    [401, "unauthenticated"],
    [403, "forbidden"],
    [404, "not_found"],
    [409, "conflict"],
    [429, "throttled"],
    [500, "server"],
    [503, "server"],
  ])("maps HTTP %i to %s", async (status, kind) => {
    const { api } = client([json({ code: "x", message: "Server says no." }, status)]);
    await expect(api.me()).rejects.toMatchObject({ kind, status, code: "x", message: "Server says no." });
  });

  it("keeps the stale_version code for the editor", async () => {
    const { api } = client([json({ code: "stale_version", message: "Changed." }, 409)]);
    await expect(api.updateCase("C0000000001", { expected_version: 1, title: "x" })).rejects.toMatchObject({ code: "stale_version" });
  });

  it("falls back to a safe message when the error body is not JSON", async () => {
    const { api } = client([new Response("<html>Bad gateway</html>", { status: 502 })]);
    const error = (await api.me().catch((e: unknown) => e)) as ApiError;
    expect(error.kind).toBe("server");
    expect(error.message).not.toContain("<html>");
  });

  it("reports network failures", async () => {
    const fetchImpl = vi.fn<typeof fetch>().mockRejectedValue(new TypeError("Failed to fetch"));
    const api = new HttpApi({ fetchImpl, cookies: () => "" });
    await expect(api.me()).rejects.toMatchObject({ kind: "network" });
  });

  it("lets aborts through untouched so callers can ignore them", async () => {
    const abort = new DOMException("aborted", "AbortError");
    const fetchImpl = vi.fn<typeof fetch>().mockRejectedValue(abort);
    const api = new HttpApi({ fetchImpl, cookies: () => "" });
    await expect(api.searchCases({ q: "x" })).rejects.toBe(abort);
  });

  it("rejects invalid JSON and unexpected shapes", async () => {
    const { api } = client([new Response("not json", { status: 200 }), json({ id: 5 })]);
    await expect(api.me()).rejects.toMatchObject({ kind: "invalid_response" });
    await expect(api.me()).rejects.toMatchObject({ kind: "invalid_response" });
  });

  it("accepts every history event shape the API sends", async () => {
    const events = [
      { action: "tagged", actor: { id: "U0000000001", name: "A" }, occurred_at: "t", version: 3, changes: { name: "Clinical review", tag: "T1" } },
      { action: "updated", actor: { id: "U0000000001", name: "A" }, occurred_at: "t", version: 2, changes: { title: { from: "a", to: "b" } } },
      { action: "created", actor: null, occurred_at: "t", version: 1, changes: { attributes: { dose: { from: null, to: "2.50" } } } },
      { action: "deleted", actor: null, occurred_at: "t", version: null, changes: null },
    ];
    const { api, fetchImpl } = client([json({ results: events })]);
    const parsed = await api.history("case", "C0000000001");
    expect(parsed).toHaveLength(4);
    expect(parsed[3]!.changes).toEqual({});
    expect(fetchImpl.mock.calls[0]![0]).toBe("/api/v1/cases/C0000000001/history");
  });

  it("unwraps list results", async () => {
    const { api, fetchImpl } = client([json({ results: [tag] })]);
    await expect(api.searchTags({ applies_to: "case" })).resolves.toEqual([tag]);
    expect(fetchImpl.mock.calls[0]![0]).toBe("/api/v1/tags?applies_to=case");
  });

  it("sends the expected version when deleting a case", async () => {
    const { api, fetchImpl } = client([new Response(null, { status: 204 })]);
    await api.deleteCase("C0000000001", 4);
    expect(fetchImpl.mock.calls[0]![0]).toBe("/api/v1/cases/C0000000001?expected_version=4");
  });

  it("applies project tags with a follow-up PATCH because create takes none", async () => {
    const project = { id: "P0000000001", name: "P", description: "", is_archived: false, workflow: { id: "G0000000001", name: "Review" }, created_at: "x", updated_at: "x", version: 1, members: [], tags: [], attributes: {} };
    const { api, fetchImpl } = client([json(project, 201), json({ ...project, version: 2, tags: [tag] })]);
    const saved = await api.createProject({ name: "P", description: "", workflow: "G0000000001", tags: ["T0000000001"], attributes: {} });
    expect(saved.tags).toHaveLength(1);
    expect(JSON.parse(String(fetchImpl.mock.calls[0]![1]!.body))).not.toHaveProperty("tags");
    expect(JSON.parse(String(fetchImpl.mock.calls[1]![1]!.body))).toEqual({ tags: ["T0000000001"], expected_version: 1 });
  });

  it("uploads avatars as multipart without a JSON content type", async () => {
    const user = { ...me, is_active: true, tags: [], notes: null, attributes: {} };
    const { api, fetchImpl } = client([json({ ...user, has_avatar: true, avatar_version: 2 })]);
    const saved = await api.uploadAvatar("U0000000001", new Blob(["x"], { type: "image/png" }));
    const init = fetchImpl.mock.calls[0]![1]!;
    expect(init.body).toBeInstanceOf(FormData);
    expect((init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
    expect(saved.avatar_version).toBe(2);
    expect(api.avatarUrl("U0000000001", 2)).toBe("/api/v1/users/U0000000001/avatar?v=2");
    expect(api.avatarUrl("U0000000001", null)).toBeNull();
  });

  it("moves a case with the step and the version it loaded", async () => {
    const { api, fetchImpl } = client([json(caseBody)]);
    await api.moveCase("C0000000001", "T0000000002", 3);
    const [url, init] = fetchImpl.mock.calls[0]!;
    expect(url).toBe("/api/v1/cases/C0000000001/step");
    expect(init!.method).toBe("POST");
    expect(JSON.parse(String(init!.body))).toEqual({ step: "T0000000002", expected_version: 3 });
    expect((init!.headers as Record<string, string>)["X-CSRFToken"]).toBe("tok123");
  });

  it("validates the board, including the null no-step column", async () => {
    const card = { ...caseBody, permissions: undefined };
    const board = {
      project: { id: "P0000000001", name: "P" },
      workflow: { id: "G0000000001", name: "Review" },
      columns: [
        { step: null, total: 1, cases: [card] },
        { step: { ...tag, id: "T0000000002", name: "Triage" }, total: 0, cases: [] },
      ],
    };
    const { api, fetchImpl } = client([json(board)]);
    const parsed = await api.getBoard("P0000000001");
    expect(parsed.columns[0]!.step).toBeNull();
    expect(parsed.columns[0]!.cases[0]!.version).toBe(3);
    expect(fetchImpl.mock.calls[0]![0]).toBe("/api/v1/projects/P0000000001/board");
  });

  it("rejects a board without its workflow as an invalid response", async () => {
    const { api } = client([json({ project: { id: "P1", name: "P" }, columns: [] })]);
    await expect(api.getBoard("P0000000001")).rejects.toMatchObject({ kind: "invalid_response" });
  });

  it("asks for the latest cases with a limit", async () => {
    const { api, fetchImpl } = client([json({ results: [] })]);
    await api.latestCases(25);
    expect(fetchImpl.mock.calls[0]![0]).toBe("/api/v1/cases/latest?limit=25");
  });

  it("removes a custom field with the confirmed count and reads usage", async () => {
    const { api, fetchImpl } = client([json({ records: 2 }), json({ values_deleted: 2 })]);
    await expect(api.attributeUsage("A0000000001")).resolves.toBe(2);
    await expect(api.removeAttribute("A0000000001", 2)).resolves.toBe(2);
    expect(fetchImpl.mock.calls[0]![0]).toBe("/api/v1/attributes/A0000000001/usage");
    expect(fetchImpl.mock.calls[1]![0]).toBe("/api/v1/attributes/A0000000001?confirm_records=2");
    expect(fetchImpl.mock.calls[1]![1]!.method).toBe("DELETE");
  });

});
