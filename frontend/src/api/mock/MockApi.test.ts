/**
 * The mock must follow the same rules as the backend, or component tests
 * would pass against behaviour the real API doesn't have.
 */
import { beforeEach, describe, expect, it } from "vitest";

import type { CaseInput } from "../client";
import { MockApi } from "./MockApi";

const PW = "correct-horse-battery";
const blank: CaseInput = { title: "Case", description: "", project: null, assignee: null, tags: [], attributes: {} };

let api: MockApi;
let admin: string;
let creator: string;
let reader: string;

beforeEach(() => {
  api = new MockApi();
  admin = api.insertUser({ email: "admin@example.com", name: "Ada", password: PW }).id;
  creator = api.insertUser({ email: "cora@example.com", name: "Cora", password: PW, role: "creator" }).id;
  reader = api.insertUser({ email: "reed@example.com", name: "Reed", password: PW }).id;
});

describe("sign-up and sign-in", () => {
  it("makes the first account an Admin and later ones Readers", async () => {
    const fresh = new MockApi();
    expect((await fresh.signup({ email: "first@example.com", password: PW, name: "First" })).role).toBe("admin");
    expect((await fresh.signup({ email: "second@example.com", password: PW, name: "Second" })).role).toBe("reader");
  });

  it("gives the first Admin a starter review workflow, once", async () => {
    const fresh = new MockApi();
    await fresh.signup({ email: "first@example.com", password: PW, name: "First" });
    await fresh.signup({ email: "second@example.com", password: PW, name: "Second" });
    fresh.signInAs((await fresh.login({ email: "first@example.com", password: PW })).id);
    const categories = await fresh.listCategories();
    expect(categories.map((c) => c.name)).toEqual(["Review"]);
    expect(categories[0]!.tags.map((t) => t.name)).toEqual(["Triage", "Clinical review", "Approved"]);
  });

  it("refuses a duplicate email case-insensitively", async () => {
    await expect(api.signup({ email: "ADMIN@example.com", password: PW, name: "X" })).rejects.toMatchObject({ kind: "conflict", code: "email_taken" });
  });

  it("rejects bad credentials without saying which part was wrong", async () => {
    const wrongPw = await api.login({ email: "admin@example.com", password: "nope" }).catch((e: unknown) => e);
    const noUser = await api.login({ email: "ghost@example.com", password: PW }).catch((e: unknown) => e);
    expect(wrongPw).toMatchObject({ message: "Email or password is incorrect." });
    expect(noUser).toMatchObject({ message: "Email or password is incorrect." });
  });

  it("requires a session", async () => {
    await expect(api.me()).rejects.toMatchObject({ kind: "unauthenticated", status: 401 });
    await api.login({ email: "reed@example.com", password: PW });
    expect((await api.me()).id).toBe(reader);
    await api.logout();
    await expect(api.searchCases({})).rejects.toMatchObject({ kind: "unauthenticated" });
  });
});

describe("case permissions", () => {
  it("lets Readers read but not write", async () => {
    api.signInAs(reader);
    await expect(api.createCase(blank)).rejects.toMatchObject({ kind: "forbidden" });
  });

  it("lets Creators create and update but not delete", async () => {
    api.signInAs(creator);
    const c = await api.createCase(blank);
    expect(c.permissions).toEqual({ can_edit: true, can_delete: false });
    const updated = await api.updateCase(c.id, { title: "New", expected_version: 1 });
    expect(updated.version).toBe(2);
    await expect(api.deleteCase(c.id)).rejects.toMatchObject({ kind: "forbidden" });
  });

  it("lets Admins delete and logs the deletion", async () => {
    api.signInAs(admin);
    const c = await api.createCase(blank);
    await api.deleteCase(c.id, 1);
    await expect(api.getCase(c.id)).rejects.toMatchObject({ kind: "not_found" });
    expect(api.deletionLog).toEqual([expect.objectContaining({ caseId: c.id, deletedBy: admin })]);
    const history = await api.history("case", c.id);
    expect(history.map((e) => e.action)).toEqual(["deleted", "created"]);
  });

  it("records tag changes as tagged/untagged events, like the API", async () => {
    api.signInAs(admin);
    const a = await api.createTag({ name: "A" });
    const b = await api.createTag({ name: "B" });
    const c = await api.createCase({ ...blank, tags: [a.id] });
    await api.updateCase(c.id, { tags: [b.id], expected_version: 1 });
    const history = await api.history("case", c.id);
    expect(history.map((e) => [e.action, e.changes.name])).toEqual([
      ["tagged", "B"],
      ["untagged", "A"],
      ["tagged", "A"],
      ["created", undefined],
    ]);
  });
});

describe("case data integrity", () => {
  beforeEach(() => api.signInAs(admin));

  it("rejects a stale version instead of overwriting", async () => {
    const c = await api.createCase(blank);
    await api.updateCase(c.id, { title: "First", expected_version: 1 });
    await expect(api.updateCase(c.id, { title: "Second", expected_version: 1 })).rejects.toMatchObject({ code: "stale_version" });
    expect((await api.getCase(c.id)).title).toBe("First");
  });

  it("does not bump the version for a no-op save", async () => {
    const c = await api.createCase(blank);
    expect((await api.updateCase(c.id, { title: "Case", expected_version: 1 })).version).toBe(1);
  });

  it("records a field-level diff with who and when", async () => {
    const c = await api.createCase(blank);
    await api.updateCase(c.id, { title: "Renamed", expected_version: 1 });
    const [latest] = await api.history("case", c.id);
    expect(latest).toMatchObject({ action: "updated", actor: { id: admin }, version: 2, changes: { title: { from: "Case", to: "Renamed" } } });
  });

  it("validates title, project and assignee", async () => {
    const err = await api.createCase({ ...blank, title: "   ", project: "P0000000000", assignee: "U0000000000" }).catch((e: unknown) => e);
    expect(err).toMatchObject({ kind: "validation", fieldErrors: { title: expect.any(Array), project: expect.any(Array), assignee: expect.any(Array) } });
  });

  it("strips control characters from text", async () => {
    const c = await api.createCase({ ...blank, title: "A\u0000B\u0007C" });
    expect(c.title).toBe("ABC");
  });

  it("allows one step per exclusive category", async () => {
    const cat = await api.createCategory({ name: "Review", exclusive: true, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    const a = await api.createTag({ name: "Triage", category: cat.id });
    const b = await api.createTag({ name: "Approved", category: cat.id });
    await expect(api.createCase({ ...blank, tags: [a.id, b.id] })).rejects.toMatchObject({ fieldErrors: { tags: expect.any(Array) } });
    const c = await api.createCase({ ...blank, tags: [a.id] });
    expect(c.tags.map((t) => t.name)).toEqual(["Triage"]);
  });

  it("keeps restricted tags for Admins", async () => {
    const cat = await api.createCategory({ name: "Sign-off", exclusive: true, restricted: true, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    const t = await api.createTag({ name: "Signed", category: cat.id });
    api.signInAs(creator);
    await expect(api.createCase({ ...blank, tags: [t.id] })).rejects.toMatchObject({ kind: "validation" });
  });

  it("enforces required and typed custom fields; numbers come back as strings", async () => {
    await api.createAttribute({ entity_type: "case", key: "score", label: "Score", data_type: "number", choices: [], is_required: true });
    await expect(api.createCase(blank)).rejects.toMatchObject({ fieldErrors: { "attributes.score": expect.any(Array) } });
    await expect(api.createCase({ ...blank, attributes: { score: "abc" } })).rejects.toMatchObject({ kind: "validation" });
    const c = await api.createCase({ ...blank, attributes: { score: 2.5 } });
    expect(c.attributes.score).toBe("2.5");
  });
});

describe("case search", () => {
  beforeEach(() => api.signInAs(admin));

  it("ranks exact id, id prefix, title prefix, then text", async () => {
    const a = await api.createCase({ ...blank, title: "Warfarin review" });
    const b = await api.createCase({ ...blank, title: "Other", description: "mentions warfarin" });
    expect((await api.searchCases({ q: a.id }))[0]!.id).toBe(a.id);
    expect((await api.searchCases({ q: a.id.slice(0, 4) })).map((c) => c.id)).toContain(a.id);
    expect((await api.searchCases({ q: "warf" })).map((c) => c.id)).toEqual([a.id, b.id]);
  });

  it("returns nothing for an empty search without filters", async () => {
    await api.createCase(blank);
    expect(await api.searchCases({})).toEqual([]);
    expect(await api.searchCases({ q: "   " })).toEqual([]);
  });

  it("tolerates odd input without throwing", async () => {
    await api.createCase(blank);
    for (const q of ["%", "_", "'; DROP TABLE cases; --", "\u0000", " ".repeat(500), "x".repeat(5000)]) {
      await expect(api.searchCases({ q })).resolves.toBeInstanceOf(Array);
    }
  });

  it("combines filters", async () => {
    const p = await api.createProject({ name: "Cardio", description: "", workflow: api.insertWorkflow().id, tags: [], attributes: {} });
    const t = await api.createTag({ name: "Urgent" });
    const hit = await api.createCase({ ...blank, title: "Alpha", project: p.id, tags: [t.id], assignee: creator });
    await api.createCase({ ...blank, title: "Alpha two", project: p.id });
    expect((await api.searchCases({ q: "alp", project: p.id, tag: [t.id], assignee: creator })).map((c) => c.id)).toEqual([hit.id]);
  });

  it("returns at most 10 recent cases for the dashboard", async () => {
    for (let i = 0; i < 12; i++) await api.createCase({ ...blank, title: `Case ${i}` });
    expect(await api.recentCases()).toHaveLength(10);
  });
});

describe("users and roles", () => {
  it("only Admins change roles", async () => {
    api.signInAs(creator);
    await expect(api.setRole(reader, "admin")).rejects.toMatchObject({ kind: "forbidden" });
    api.signInAs(admin);
    expect((await api.setRole(reader, "creator")).role).toBe("creator");
  });

  it("never demotes the last Admin", async () => {
    api.signInAs(admin);
    await expect(api.setRole(admin, "reader")).rejects.toMatchObject({ code: "last_admin" });
  });

  it("stops a demoted Admin on their next action", async () => {
    api.signInAs(admin);
    await api.setRole(creator, "admin");
    api.signInAs(creator);
    await api.setRole(admin, "reader");
    api.signInAs(admin);
    await expect(api.setRole(reader, "admin")).rejects.toMatchObject({ kind: "forbidden" });
  });

  it("hides email, notes and custom fields from other non-admins", async () => {
    api.signInAs(admin);
    await api.updateUser(creator, { notes: "Private" });
    api.signInAs(reader);
    const seen = await api.getUser(creator);
    expect(seen).toMatchObject({ email: null, notes: null, attributes: null });
    api.signInAs(creator);
    expect((await api.getUser(creator)).email).toBe("cora@example.com");
    expect((await api.getUser(creator)).notes).toBeNull();
  });

  it("lets users edit only their own name and bio", async () => {
    api.signInAs(reader);
    expect((await api.updateUser(reader, { name: "Reed R." })).name).toBe("Reed R.");
    await expect(api.updateUser(reader, { email: "new@example.com" })).rejects.toMatchObject({ kind: "forbidden" });
    await expect(api.updateUser(creator, { name: "Hacked" })).rejects.toMatchObject({ kind: "forbidden" });
  });

  it("blocks self-deactivation", async () => {
    api.signInAs(admin);
    await expect(api.updateUser(admin, { is_active: false })).rejects.toMatchObject({ code: "self_deactivate" });
  });

  it("validates avatar uploads", async () => {
    api.signInAs(reader);
    await expect(api.uploadAvatar(reader, new Blob(["x"], { type: "text/plain" }))).rejects.toMatchObject({ kind: "validation" });
    await expect(api.uploadAvatar(creator, new Blob(["x"], { type: "image/png" }))).rejects.toMatchObject({ kind: "forbidden" });
    const user = await api.uploadAvatar(reader, new Blob(["x"], { type: "image/png" }));
    expect(user).toMatchObject({ has_avatar: true, avatar_version: 1 });
  });
});

describe("projects, tags and fields", () => {
  it("restricts project management to Admins", async () => {
    api.signInAs(creator);
    await expect(api.createProject({ name: "X", description: "", workflow: api.insertWorkflow().id, tags: [], attributes: {} })).rejects.toMatchObject({ kind: "forbidden" });
  });

  it("refuses duplicate project names and deleting projects in use", async () => {
    api.signInAs(admin);
    const p = await api.createProject({ name: "Cardio", description: "", workflow: api.insertWorkflow().id, tags: [], attributes: {} });
    await expect(api.createProject({ name: "cardio", description: "", workflow: api.insertWorkflow().id, tags: [], attributes: {} })).rejects.toMatchObject({ kind: "validation" });
    await api.createCase({ ...blank, project: p.id });
    await expect(api.deleteProject(p.id)).rejects.toMatchObject({ code: "has_cases" });
  });

  it("returns members only on project detail", async () => {
    api.signInAs(admin);
    const p = await api.createProject({ name: "Onc", description: "", workflow: api.insertWorkflow().id, tags: [], attributes: {} });
    await api.addMember(p.id, reader);
    expect((await api.getProject(p.id)).members).toEqual([{ id: reader, name: "Reed" }]);
    expect((await api.searchProjects())[0]!.members).toBeNull();
    api.signInAs(reader);
    expect(await api.searchProjects({ mine: true })).toHaveLength(1);
  });

  it("lets Creators make free tags but not category tags", async () => {
    api.signInAs(admin);
    const cat = await api.createCategory({ name: "Review", exclusive: true, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    api.signInAs(creator);
    await expect(api.createTag({ name: "Free" })).resolves.toMatchObject({ category: null });
    await expect(api.createTag({ name: "Step", category: cat.id })).rejects.toMatchObject({ kind: "forbidden" });
  });

  it("refuses making a category exclusive while a case holds two of its tags", async () => {
    api.signInAs(admin);
    const cat = await api.createCategory({ name: "Area", exclusive: false, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    const a = await api.createTag({ name: "A", category: cat.id });
    const b = await api.createTag({ name: "B", category: cat.id });
    await api.createCase({ ...blank, tags: [a.id, b.id] });
    await expect(api.updateCategory(cat.id, { exclusive: true })).rejects.toMatchObject({ code: "exclusive_violation" });
  });

  it("refuses removing a choice still in use", async () => {
    api.signInAs(admin);
    const def = await api.createAttribute({ entity_type: "case", key: "priority", label: "Priority", data_type: "choice", choices: ["Low", "High"], is_required: false });
    await api.createCase({ ...blank, attributes: { priority: "High" } });
    await expect(api.updateAttribute(def.id, { choices: ["Low"] })).rejects.toMatchObject({ code: "choice_in_use" });
  });

  it("validates field keys", async () => {
    api.signInAs(admin);
    await expect(api.createAttribute({ entity_type: "case", key: "Bad Key", label: "X", data_type: "text", choices: [], is_required: false })).rejects.toMatchObject({ kind: "validation" });
  });
});

describe("review workflows, the board and removing fields", () => {
  async function setup() {
    api.signInAs(admin);
    const flow = api.insertWorkflow();
    const [triage, review] = flow.stepIds as [string, string];
    const p = await api.createProject({ name: "Cardio", description: "", workflow: flow.id, tags: [], attributes: {} });
    const c = await api.createCase({ ...blank, project: p.id, tags: [triage] });
    return { flow, p, c, triage, review };
  }

  it("requires a usable workflow on projects", async () => {
    api.signInAs(admin);
    await expect(api.createProject({ name: "X", description: "", workflow: "", tags: [], attributes: {} })).rejects.toMatchObject({ fieldErrors: { workflow: ["Choose a review workflow."] } });
    const plain = await api.createCategory({ name: "Plain", exclusive: false, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    await expect(api.createProject({ name: "X", description: "", workflow: plain.id, tags: [], attributes: {} })).rejects.toMatchObject({ kind: "validation" });
    const empty = await api.createCategory({ name: "Empty", exclusive: true, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    await expect(api.createProject({ name: "X", description: "", workflow: empty.id, tags: [], attributes: {} })).rejects.toMatchObject({ fieldErrors: { workflow: [expect.stringMatching(/no active steps/)] } });
  });

  it("protects a workflow that projects use", async () => {
    const { flow } = await setup();
    await expect(api.updateCategory(flow.id, { exclusive: false })).rejects.toMatchObject({ code: "workflow_in_use" });
    await expect(api.updateCategory(flow.id, { applies_to_cases: false, applies_to_users: true })).rejects.toMatchObject({ code: "workflow_in_use" });
    for (const id of flow.stepIds.slice(0, -1)) await api.updateTag(id, { is_active: false });
    await expect(api.updateTag(flow.stepIds.at(-1)!, { is_active: false })).rejects.toMatchObject({ code: "last_step" });
  });

  it("refuses workflow edits that would reopen completed cases", async () => {
    const { flow, c, review } = await setup();
    const approved = flow.stepIds.at(-1)!;
    let current = await api.moveCase(c.id, review, c.version);
    current = await api.moveCase(c.id, approved, current.version);
    await expect(api.createTag({ name: "Archived", category: flow.id })).rejects.toMatchObject({ code: "completed_cases", message: expect.stringMatching(/^1 case completed at "Approved"/) });
    expect((await api.listCategories()).find((g) => g.id === flow.id)!.tags.map((t) => t.name)).not.toContain("Archived");
    await expect(api.updateTag(approved, { position: 0 })).rejects.toMatchObject({ code: "completed_cases" });
    await expect(api.updateTag(approved, { is_active: false })).rejects.toMatchObject({ code: "completed_cases" });
    expect((await api.updateTag(approved, { name: "Signed off" })).name).toBe("Signed off");
    expect((await api.getCase(c.id)).review?.complete).toBe(true);
  });

  it("refuses workflow edits that would complete cases nobody approved", async () => {
    const { flow, c, review } = await setup();
    await api.moveCase(c.id, review, c.version);
    await expect(api.updateTag(flow.stepIds.at(-1)!, { is_active: false })).rejects.toMatchObject({ code: "completed_cases", message: expect.stringMatching(/without an Admin's approval/) });
    expect((await api.createTag({ name: "Archived", category: flow.id })).name).toBe("Archived");
  });

  it("builds the board like the API", async () => {
    const { p, c } = await setup();
    await api.createCase({ ...blank, title: "Unsorted", project: p.id });
    const board = await api.getBoard(p.id);
    expect(board.columns.map((col) => col.step?.name ?? null)).toEqual([null, "Triage", "Clinical review", "Approved"]);
    expect(board.columns[1]!.cases.map((x) => x.id)).toEqual([c.id]);
    expect(board.columns[1]!.total).toBe(1);
  });

  it("moves cases with the same checks as the API", async () => {
    const { c, review, triage } = await setup();
    await expect(api.moveCase(c.id, review, c.version + 1)).rejects.toMatchObject({ code: "stale_version" });
    const moved = await api.moveCase(c.id, review, c.version);
    expect(moved.tags.map((t) => t.id)).toEqual([review]);
    expect(moved.version).toBe(c.version + 1);
    expect((await api.moveCase(c.id, review, moved.version)).version).toBe(moved.version);
    const events = (await api.history("case", c.id)).slice(0, 2).map((e) => e.action);
    expect(events.sort()).toEqual(["tagged", "untagged"]);
    api.signInAs(reader);
    await expect(api.moveCase(c.id, triage, moved.version)).rejects.toMatchObject({ kind: "forbidden" });
    api.signInAs(creator);
    const loose = await api.createCase(blank);
    await expect(api.moveCase(loose.id, triage, loose.version)).rejects.toMatchObject({ fieldErrors: { step: ["Add the case to a project first."] } });
    const other = api.insertWorkflow("Other", ["Elsewhere"]);
    await expect(api.moveCase(c.id, other.stepIds[0]!, moved.version)).rejects.toMatchObject({ kind: "validation" });
  });

  it("lists everyone's latest cases", async () => {
    api.signInAs(creator);
    for (let n = 0; n < 30; n += 1) await api.createCase({ ...blank, title: `c${n}` });
    api.signInAs(reader);
    const latest = await api.latestCases();
    expect(latest).toHaveLength(25);
    expect(latest[0]!.title).toBe("c29");
  });

  it("deletes unused fields and asks for the count before deleting values", async () => {
    api.signInAs(admin);
    const unused = await api.createAttribute({ entity_type: "case", key: "a", label: "A", data_type: "text", choices: [], is_required: false });
    const used = await api.createAttribute({ entity_type: "case", key: "b", label: "B", data_type: "text", choices: [], is_required: false });
    const c = await api.createCase({ ...blank, attributes: { b: "x" } });
    expect(await api.removeAttribute(unused.id)).toBe(0);
    expect(await api.attributeUsage(used.id)).toBe(1);
    await expect(api.removeAttribute(used.id)).rejects.toMatchObject({ code: "field_in_use" });
    await expect(api.removeAttribute(used.id, 2)).rejects.toMatchObject({ code: "field_in_use" });
    expect(await api.removeAttribute(used.id, 1)).toBe(1);
    expect(await api.listAttributes("case")).toEqual([]);
    expect((await api.getCase(c.id)).attributes).toEqual({});
    api.signInAs(creator);
    await expect(api.attributeUsage(used.id)).rejects.toMatchObject({ kind: "forbidden" });
  });

});

describe("review order (same rules as cases.review)", () => {
  async function setup() {
    api.signInAs(admin);
    const flow = api.insertWorkflow();
    const [triage, review, approved] = flow.stepIds as [string, string, string];
    const project = await api.createProject({ name: "Cardiology", description: "", workflow: flow.id, tags: [], attributes: {} });
    api.signInAs(creator);
    const c = await api.createCase({ ...blank, project: project.id, tags: [triage] });
    return { c, triage, review, approved, project };
  }

  it("starts at the first step only", async () => {
    const { review, project } = await setup();
    await expect(api.createCase({ ...blank, project: project.id, tags: [review] })).rejects.toMatchObject({ code: "review_order", fieldErrors: { tags: expect.any(Array) } });
  });

  it("refuses skipping a step, even for Admins", async () => {
    const { c, approved } = await setup();
    api.signInAs(admin);
    await expect(api.moveCase(c.id, approved, c.version)).rejects.toMatchObject({ status: 400, code: "review_order", fieldErrors: { step: [expect.stringContaining('"Clinical review"')] } });
  });

  it("leaves approval and reopening to Admins and reports the status", async () => {
    const { c, triage, review, approved } = await setup();
    const atReview = await api.moveCase(c.id, review, c.version);
    expect(atReview.review).toMatchObject({ step: { name: "Clinical review" }, next_needs_admin: true, can_advance: false, complete: false });
    await expect(api.moveCase(c.id, approved, atReview.version)).rejects.toMatchObject({ status: 403 });
    await expect(api.updateCase(c.id, { tags: [approved], expected_version: atReview.version })).rejects.toMatchObject({ status: 403 });
    api.signInAs(admin);
    const done = await api.moveCase(c.id, approved, atReview.version);
    expect(done.review).toMatchObject({ complete: true, next_step: null, can_advance: false });
    api.signInAs(creator);
    await expect(api.moveCase(c.id, triage, done.version)).rejects.toMatchObject({ status: 403 });
    await expect(api.updateCase(c.id, { tags: [], expected_version: done.version })).rejects.toMatchObject({ status: 403 });
    api.signInAs(admin);
    expect((await api.moveCase(c.id, triage, done.version)).review?.step?.name).toBe("Triage");
  });

  it("lets Creators send a case back", async () => {
    const { c, triage, review } = await setup();
    const moved = await api.moveCase(c.id, review, c.version);
    expect((await api.moveCase(c.id, triage, moved.version)).review?.step?.name).toBe("Triage");
  });

  it("has no review for a case outside projects", async () => {
    api.signInAs(creator);
    expect((await api.createCase(blank)).review).toBeNull();
  });
});

describe("steps that need an Admin", () => {
  it("refuses a Creator moving a case into a step an Admin marked", async () => {
    api.signInAs(admin);
    const flow = api.insertWorkflow();
    const [triage, review] = flow.stepIds as [string, string, string];
    const project = await api.createProject({ name: "Cardiology", description: "", workflow: flow.id, tags: [], attributes: {} });
    await api.updateTag(review, { requires_admin: true });
    api.signInAs(creator);
    const c = await api.createCase({ ...blank, project: project.id, tags: [triage] });
    expect(c.review).toMatchObject({ next_needs_admin: true, can_advance: false });
    await expect(api.moveCase(c.id, review, c.version)).rejects.toMatchObject({ status: 403, message: 'Only an Admin can move a case to "Clinical review".' });
    await expect(api.createTag({ name: "Gate", category: flow.id, requires_admin: true })).rejects.toMatchObject({ status: 403 });
    api.signInAs(admin);
    await api.updateTag(review, { requires_admin: false });
    api.signInAs(creator);
    expect((await api.moveCase(c.id, review, c.version)).review?.step?.name).toBe("Clinical review");
  });
});
