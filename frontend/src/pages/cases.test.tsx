import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/errors";
import { locationText, makeWorld, renderApp, signedIn } from "../test/utils";

const blank = { title: "Case", description: "", project: null, assignee: null, tags: [], attributes: {} };

describe("dashboard", () => {
  it("lists the user's 10 most recent cases, newest first", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    for (let i = 1; i <= 12; i++) await world.api.createCase({ ...blank, title: `Case ${i}` });
    renderApp(world.api, "/");
    const table = await screen.findByRole("table", { name: "Your most recent cases" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(10);
    expect(rows[0]).toHaveTextContent("Case 12");
  });

  it("shows an empty state", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    renderApp(world.api, "/");
    expect(await screen.findByText("No cases yet")).toBeInTheDocument();
  });

  it("recovers from a failed load with Try again", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    const spy = vi.spyOn(world.api, "recentCases").mockRejectedValueOnce(new ApiError("server", "Couldn't load cases."));
    const { user } = renderApp(world.api, "/");
    expect(await screen.findByRole("alert")).toHaveTextContent("Couldn't load cases.");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("No cases yet")).toBeInTheDocument();
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("offers sign-in when the session expired", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    vi.spyOn(world.api, "recentCases").mockRejectedValue(new ApiError("unauthenticated", "Your session has ended."));
    renderApp(world.api, "/");
    expect(await screen.findByRole("link", { name: "Sign in" })).toBeInTheDocument();
  });
});

describe("case lifecycle", () => {
  it("creates, reads, updates and deletes a case", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const project = await world.api.createProject({ name: "Cardiology", description: "", workflow: world.api.insertWorkflow().id, tags: [], attributes: {} });
    const review = await world.api.createCategory({ name: "Review", exclusive: true, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    const triage = await world.api.createTag({ name: "Triage", category: review.id });
    const approved = await world.api.createTag({ name: "Approved", category: review.id });
    await world.api.createAttribute({ entity_type: "case", key: "priority", label: "Priority", data_type: "choice", choices: ["Low", "High"], is_required: true });

    const { user } = renderApp(world.api, "/cases/new");
    // Create
    await user.type(await screen.findByLabelText(/^Title/), "Warfarin dosing");
    await user.type(screen.getByLabelText("Description"), "Needs review.");
    await user.selectOptions(screen.getByLabelText("Project"), project.id);
    await user.selectOptions(screen.getByLabelText("Assignee"), world.creator.id);
    await user.selectOptions(screen.getByLabelText("Review"), triage.id);
    await user.click(screen.getByRole("button", { name: "Create case" }));
    expect(await screen.findByText("This field is required.")).toBeInTheDocument();
    await user.selectOptions(screen.getByLabelText(/^Priority/), "High");
    await user.click(screen.getByRole("button", { name: "Create case" }));

    // Read
    await screen.findByRole("heading", { name: "Warfarin dosing" });
    expect(screen.getByText("Case saved.")).toBeInTheDocument();
    const id = locationText().split("/")[2]!;
    expect(id).toMatch(/^C[0-9A-Z]{10}$/);
    expect(screen.getByText("Needs review.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Cardiology" })).toBeInTheDocument();
    expect(screen.getByText("High")).toBeInTheDocument();
    expect(await screen.findByText(/created/)).toBeInTheDocument();

    // Update: move to the next review step and rename
    await user.click(screen.getByRole("link", { name: "Update case" }));
    const title = await screen.findByLabelText(/^Title/);
    expect(screen.getByText(id)).toBeInTheDocument();
    await user.clear(title);
    await user.type(title, "Warfarin dosing (urgent)");
    await user.selectOptions(screen.getByLabelText("Review"), approved.id);
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByRole("heading", { name: "Warfarin dosing (urgent)" });
    const saved = await world.api.getCase(id);
    expect(saved.version).toBe(2);
    expect(saved.tags.map((t) => t.name)).toEqual(["Approved"]);
    expect(await screen.findByText(/Warfarin dosing → Warfarin dosing \(urgent\)/)).toBeInTheDocument();

    // Delete, with confirmation
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete case" }));
    await screen.findByText(/Welcome back/);
    await expect(world.api.getCase(id)).rejects.toMatchObject({ kind: "not_found" });
    expect(world.api.deletionLog).toHaveLength(1);
  });

  it("shows Update but not Delete to Creators, and neither to Readers", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    const c = await world.api.createCase(blank);
    const first = renderApp(world.api, `/cases/${c.id}`);
    await screen.findByRole("heading", { name: "Case" });
    expect(screen.getByRole("link", { name: "Update case" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    first.unmount();
    signedIn(world, "reader");
    renderApp(world.api, `/cases/${c.id}`);
    await screen.findByRole("heading", { name: "Case" });
    expect(screen.queryByRole("link", { name: "Update case" })).toBeNull();
  });

  it("warns instead of overwriting someone else's newer save", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const c = await world.api.createCase(blank);
    const { user } = renderApp(world.api, `/cases/${c.id}/edit`);
    const title = await screen.findByLabelText(/^Title/);
    // Someone else saves while this editor is open.
    await world.api.updateCase(c.id, { title: "Their change", expected_version: 1 });
    await user.clear(title);
    await user.type(title, "My change");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Someone else changed this case");
    expect((await world.api.getCase(c.id)).title).toBe("Their change");
    await user.click(screen.getByRole("button", { name: "Reload case" }));
    await waitFor(() => expect(screen.getByLabelText(/^Title/)).toHaveValue("Their change"));
  });

  it("shows server field errors next to the field", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    vi.spyOn(world.api, "createCase").mockRejectedValue(
      new ApiError("validation", "Please correct the highlighted fields.", { fieldErrors: { title: ["Title is too similar to an existing case."] } }),
    );
    const { user } = renderApp(world.api, "/cases/new");
    await user.type(await screen.findByLabelText(/^Title/), "X");
    await user.click(screen.getByRole("button", { name: "Create case" }));
    expect(await screen.findByText("Title is too similar to an existing case.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Title/)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByRole("button", { name: "Create case" })).toBeEnabled();
  });

  it("requires a title before calling the server", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    const create = vi.spyOn(world.api, "createCase");
    const { user } = renderApp(world.api, "/cases/new");
    await user.type(await screen.findByLabelText(/^Title/), "   ");
    await user.click(screen.getByRole("button", { name: "Create case" }));
    expect(screen.getByText("Enter a title.")).toBeInTheDocument();
    expect(create).not.toHaveBeenCalled();
  });

  it("reports a failed delete and keeps the case on screen", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const c = await world.api.createCase(blank);
    vi.spyOn(world.api, "deleteCase").mockRejectedValue(new ApiError("conflict", "Someone else changed this case. Reload before deleting it.", { code: "stale_version" }));
    const { user } = renderApp(world.api, `/cases/${c.id}`);
    await user.click(await screen.findByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete case" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Reload before deleting");
    expect(screen.getByRole("heading", { name: "Case" })).toBeInTheDocument();
  });

  it("shows Not found for an unknown or malformed case id", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    renderApp(world.api, "/cases/C0000000000");
    expect(await screen.findByRole("heading", { name: "Not found" })).toBeInTheDocument();
  });

  it("renders user-entered text as text", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    const c = await world.api.createCase({ ...blank, title: "<img src=x onerror=alert(1)>", description: "<script>alert(1)</script>" });
    const { container } = renderApp(world.api, `/cases/${c.id}`);
    await screen.findByRole("heading", { name: c.title });
    expect(container.querySelector("img[src=x]")).toBeNull();
    expect(container.querySelector("script")).toBeNull();
  });

  it("presets the project when created from a project page", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const p = await world.api.createProject({ name: "Oncology", description: "", workflow: world.api.insertWorkflow().id, tags: [], attributes: {} });
    renderApp(world.api, `/cases/new?project=${p.id}`);
    expect(await screen.findByLabelText("Project")).toHaveValue(p.id);
  });
});

describe("cases search page", () => {
  it("combines text, project, tag and assignee filters", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const p = await world.api.createProject({ name: "Cardio", description: "", workflow: world.api.insertWorkflow().id, tags: [], attributes: {} });
    const t = await world.api.createTag({ name: "Urgent" });
    await world.api.createCase({ ...blank, title: "Alpha match", project: p.id, tags: [t.id], assignee: world.reader.id });
    await world.api.createCase({ ...blank, title: "Alpha other" });
    const { user } = renderApp(world.api, "/cases");
    expect(await screen.findByRole("heading", { name: "Most recent cases" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("Text or case id"), "alp");
    await waitFor(() => expect(screen.getAllByRole("row")).toHaveLength(3));
    await waitFor(() => expect(screen.getByLabelText("Tag")).toContainHTML("Urgent"));
    await user.selectOptions(screen.getByLabelText("Project"), p.id);
    await user.selectOptions(screen.getByLabelText("Tag"), t.id);
    await user.selectOptions(screen.getByLabelText("Assignee"), world.reader.id);
    await waitFor(() => expect(screen.getAllByRole("row")).toHaveLength(2));
    expect(screen.getByRole("link", { name: "Alpha match" })).toBeInTheDocument();
    expect(locationText()).toContain(`project=${p.id}`);
  });
});

describe("cases page before a search", () => {
  it("lists the 25 most recently updated cases, newest first", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    for (let n = 1; n <= 27; n += 1) await world.api.createCase({ ...blank, title: `Case number ${n}` });
    renderApp(world.api, "/cases");
    const table = await screen.findByRole("table", { name: "Most recent cases" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(25);
    expect(rows[0]).toHaveTextContent("Case number 27");
    expect(rows[24]).toHaveTextContent("Case number 3");
  });

  it("goes back to the recent list when the search is cleared", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    await world.api.createCase({ ...blank, title: "Alpha" });
    await world.api.createCase({ ...blank, title: "Beta" });
    const { user } = renderApp(world.api, "/cases");
    await screen.findByRole("table", { name: "Most recent cases" });
    await user.type(screen.getByLabelText("Text or case id"), "alp");
    await screen.findByRole("table", { name: "Matching cases" });
    await waitFor(() => expect(screen.queryByRole("link", { name: "Beta" })).toBeNull());
    await user.clear(screen.getByLabelText("Text or case id"));
    expect(await screen.findByRole("table", { name: "Most recent cases" })).toBeInTheDocument();
  });

  it("says when there are no cases at all", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    renderApp(world.api, "/cases");
    expect(await screen.findByText("No cases yet")).toBeInTheDocument();
  });
});
