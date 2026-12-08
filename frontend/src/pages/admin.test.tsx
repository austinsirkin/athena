import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/errors";
import { PASSWORD, makeWorld, renderApp, signedIn } from "../test/utils";
import { countOf, keyFromLabel, parseChoices } from "./FieldsAdminPage";
import { finalStepId, gateFor, nextPosition, reorder } from "./TagsAdminPage";

function rowFor(name: string) {
  return screen.getByRole("link", { name }).closest("li")!;
}

describe("Permissions page", () => {
  it("lists the 20 most recently created users", async () => {
    const world = makeWorld();
    for (let i = 0; i < 25; i++) world.api.insertUser({ email: `u${i}@example.com`, name: `User ${i}`, password: PASSWORD });
    signedIn(world, "admin");
    renderApp(world.api, "/admin/permissions");
    await screen.findByText("20 most recently created users");
    const items = await screen.findAllByRole("group", { name: /Role for/ });
    expect(items).toHaveLength(20);
    expect(screen.getByRole("link", { name: "User 24" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Ada Admin" })).toBeNull();
  });

  it("changes a role after re-checking that the actor is an Admin", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const me = vi.spyOn(world.api, "me");
    const { user } = renderApp(world.api, "/admin/permissions");
    await screen.findByRole("link", { name: "Reed Reader" });
    const callsBefore = me.mock.calls.length;
    await user.click(within(rowFor("Reed Reader")).getByRole("radio", { name: "Creator" }));
    expect(await screen.findByText("Reed Reader is now Creator.")).toBeInTheDocument();
    expect(me.mock.calls.length).toBe(callsBefore + 1);
    expect((await world.api.getUser(world.reader.id)).role).toBe("creator");
    expect(within(rowFor("Reed Reader")).getByRole("radio", { name: "Creator" })).toBeChecked();
  });

  it("refuses when the actor was demoted in the meantime", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.setRole(world.creator.id, "admin");
    const { user } = renderApp(world.api, "/admin/permissions");
    await screen.findByRole("link", { name: "Reed Reader" });
    // Another Admin demotes this one while the page is open.
    world.api.signInAs(world.creator.id);
    await world.api.setRole(world.admin.id, "reader");
    world.api.signInAs(world.admin.id);
    const setRole = vi.spyOn(world.api, "setRole");
    await user.click(within(rowFor("Reed Reader")).getByRole("radio", { name: "Admin" }));
    // The fresh role check fails, so the page closes instead of changing anyone.
    expect(await screen.findByRole("heading", { name: "Not allowed" })).toBeInTheDocument();
    expect(setRole).not.toHaveBeenCalled();
    expect((await world.api.getUser(world.reader.id)).role).toBe("reader");
  });

  it("explains why the last Admin can't be demoted and keeps the radio unchanged", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, "/admin/permissions");
    await screen.findByRole("link", { name: "Ada Admin" });
    await user.click(within(rowFor("Ada Admin")).getByRole("radio", { name: "Reader" }));
    expect(await screen.findByText("Athena needs at least one active Admin.")).toBeInTheDocument();
    expect(within(rowFor("Ada Admin")).getByRole("radio", { name: "Admin" })).toBeChecked();
  });

  it("searches by name fragment, id and permission level", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, "/admin/permissions");
    await screen.findByRole("link", { name: "Reed Reader" });
    await user.type(screen.getByLabelText(/Search users/), "cor");
    expect(await screen.findByRole("link", { name: "Cora Creator" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("link", { name: "Reed Reader" })).toBeNull());
    await user.clear(screen.getByLabelText(/Search users/));
    await user.type(screen.getByLabelText(/Search users/), world.reader.id);
    expect(await screen.findByRole("link", { name: "Reed Reader" })).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("link", { name: "Cora Creator" })).toBeNull());
    await user.clear(screen.getByLabelText(/Search users/));
    await user.selectOptions(screen.getByLabelText("Permission level"), "admin");
    expect(await screen.findByRole("link", { name: "Ada Admin" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Reed Reader" })).toBeNull();
  });

  it("is not available to non-Admins", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    renderApp(world.api, "/admin/permissions");
    expect(await screen.findByRole("heading", { name: "Not allowed" })).toBeInTheDocument();
  });

  it("shows a load failure with retry", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    vi.spyOn(world.api, "recentUsers").mockRejectedValueOnce(new ApiError("network", ""));
    const { user } = renderApp(world.api, "/admin/permissions");
    expect(await screen.findByRole("alert")).toHaveTextContent("Can't reach the server");
    await user.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: "Reed Reader" })).toBeInTheDocument();
  });
});

describe("Tags & review steps", () => {
  it("lets Admins choose which steps need an Admin; the last step always does", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const flow = world.api.insertWorkflow();
    const { user } = renderApp(world.api, "/admin/tags");
    const approved = await screen.findByRole("checkbox", { name: "Only Admins move cases to Approved" });
    expect(approved).toBeChecked();
    expect(approved).toBeDisabled();
    const review = screen.getByRole("checkbox", { name: "Only Admins move cases to Clinical review" });
    expect(review).not.toBeChecked();
    await user.click(review);
    await waitFor(async () => expect((await world.api.listCategories()).flatMap((c) => c.tags).find((t) => t.id === flow.stepIds[1])?.requires_admin).toBe(true));
    expect(await screen.findByRole("checkbox", { name: "Only Admins move cases to Clinical review" })).toBeChecked();
    // and it can be changed back at any time
    await user.click(screen.getByRole("checkbox", { name: "Only Admins move cases to Clinical review" }));
    await waitFor(async () => expect((await world.api.listCategories()).flatMap((c) => c.tags).find((t) => t.id === flow.stepIds[1])?.requires_admin).toBe(false));
  });

  it("offers no Admin setting on free tags", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createTag({ name: "Urgent" });
    renderApp(world.api, "/admin/tags");
    await screen.findByLabelText("Name for Urgent");
    expect(screen.queryByRole("checkbox", { name: /Only Admins move cases/ })).toBeNull();
  });

  it("works out the final step and each step's setting", () => {
    const t = (id: string, is_active = true) => ({ id, name: id, color: "#000000", description: "", position: 0, is_active, requires_admin: false, category: null });
    expect(finalStepId([t("a"), t("b"), t("c", false)])).toBe("b");
    expect(finalStepId([])).toBeNull();
    expect(gateFor(t("b"), true, "b")).toBe("final");
    expect(gateFor(t("a"), true, "b")).toBe("editable");
    expect(gateFor(t("a"), false, null)).toBe("none");
  });

  it("creates a workflow and names, orders and renames its steps", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, "/admin/tags");
    await screen.findByText("No categories yet");
    await user.type(screen.getByLabelText(/^Name/), "Clinical review");
    await user.click(screen.getByRole("button", { name: "Create" }));
    await screen.findByRole("heading", { name: /Clinical review/ });
    for (const step of ["Approved", "Triage"]) {
      await user.type(screen.getByLabelText("New step"), step);
      await user.click(screen.getAllByRole("button", { name: "Add" })[0]!);
      await screen.findByDisplayValue(step);
    }
    await user.click(screen.getByRole("button", { name: "Move Triage up" }));
    await waitFor(async () => {
      const [category] = await world.api.listCategories();
      expect(category!.tags.map((t) => t.name)).toEqual(["Triage", "Approved"]);
    });
    const name = await screen.findByLabelText("Name for Approved");
    await user.clear(name);
    await user.type(name, "Signed off");
    await user.click(within(name.closest("li")!).getByRole("button", { name: "Save" }));
    await screen.findByLabelText("Name for Signed off");
    const [category] = await world.api.listCategories();
    expect(category).toMatchObject({ exclusive: true, applies_to_cases: true });
  });

  it("shows server errors inline", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createTag({ name: "Urgent" });
    const { user } = renderApp(world.api, "/admin/tags");
    await user.type(await screen.findByLabelText("New free tag"), "urgent");
    await user.click(screen.getAllByRole("button", { name: "Add" }).at(-1)!);
    expect(await screen.findByText("A tag with this name already exists here.")).toBeInTheDocument();
  });

  it("adds new steps after the last one, even when the API defaults position to 0", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createCategory({ name: "Review", exclusive: true, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    const { user } = renderApp(world.api, "/admin/tags");
    for (const step of ["Triage", "Clinical review", "Approved"]) {
      await user.type(await screen.findByLabelText("New step"), step);
      await user.click(screen.getAllByRole("button", { name: "Add" })[0]!);
      await screen.findByDisplayValue(step);
    }
    const [category] = await world.api.listCategories();
    expect(category!.tags.map((t) => [t.name, t.position])).toEqual([
      ["Triage", 0],
      ["Clinical review", 1],
      ["Approved", 2],
    ]);
    expect(nextPosition([])).toBe(0);
  });

  it("computes reorder changes", () => {
    const t = (id: string, position: number) => ({ id, position }) as never;
    expect(reorder([t("a", 0), t("b", 1), t("c", 2)], 2, -1)).toEqual([
      { id: "c", position: 1 },
      { id: "b", position: 2 },
    ]);
    expect(reorder([t("a", 0)], 0, -1)).toEqual([]);
    expect(reorder([t("a", 0), t("b", 1)], 1, 1)).toEqual([]);
  });
});

describe("Custom fields", () => {
  it("adds a choice field that then appears on the case form", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, "/admin/fields");
    await screen.findByText(/No custom fields on cases/);
    await user.type(screen.getByLabelText(/^Label/), "Specimen type");
    expect(screen.getByLabelText(/^Key/)).toHaveValue("specimen_type");
    await user.selectOptions(screen.getByLabelText("Type"), "choice");
    await user.click(screen.getByRole("button", { name: "Add field" }));
    expect(await screen.findByText("Add at least one option.")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Options (one per line)"), "Blood{Enter}Saliva");
    await user.click(screen.getByRole("button", { name: "Add field" }));
    expect(await screen.findByText("specimen_type")).toBeInTheDocument();
    const [def] = await world.api.listAttributes("case");
    expect(def).toMatchObject({ key: "specimen_type", data_type: "choice", choices: ["Blood", "Saliva"] });
  });

  it("switches record type", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, "/admin/fields");
    await user.click(await screen.findByRole("tab", { name: "Users" }));
    expect(await screen.findByText(/No custom fields on users/)).toBeInTheDocument();
  });

  it("asks before removing an unused field, then deletes it", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createAttribute({ entity_type: "case", key: "due_date", label: "Due date", data_type: "date", choices: [], is_required: false });
    const { user } = renderApp(world.api, "/admin/fields");
    const row = (await screen.findByText("due_date")).closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Remove" }));
    expect(await within(row).findByText('Remove "Due date"? No records use it.')).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Remove field" }));
    expect(await screen.findByText('Removed "Due date".')).toBeInTheDocument();
    expect(await screen.findByText(/No custom fields on cases/)).toBeInTheDocument();
    expect(await world.api.listAttributes("case")).toEqual([]);
  });

  it("says how many records hold values before deleting a field in use", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createAttribute({ entity_type: "case", key: "ward", label: "Ward", data_type: "text", choices: [], is_required: false });
    const a = await world.api.createCase({ title: "A", description: "", project: null, assignee: null, tags: [], attributes: { ward: "4B" } });
    await world.api.createCase({ title: "B", description: "", project: null, assignee: null, tags: [], attributes: { ward: "2A" } });
    const remove = vi.spyOn(world.api, "removeAttribute");
    const { user } = renderApp(world.api, "/admin/fields");
    const row = (await screen.findByText("ward")).closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Remove" }));
    expect(await within(row).findByRole("alert")).toHaveTextContent('2 cases have a value for "Ward". Removing the field deletes those values for good');
    expect(remove).not.toHaveBeenCalled();
    await user.click(within(row).getByRole("button", { name: "Delete field and 2 values" }));
    expect(await screen.findByText('Removed "Ward" and its values on 2 cases.')).toBeInTheDocument();
    expect(remove).toHaveBeenCalledWith(expect.any(String), 2);
    expect((await world.api.getCase(a.id)).attributes).toEqual({});
    const cleared = (await world.api.history("case", a.id)).find((e) => e.action === "attribute_cleared");
    expect(cleared?.changes).toMatchObject({ attributes: { ward: { from: "4B", to: null } }, field_removed: "Ward" });
  });

  it("asks again with the new number if someone fills the field in meanwhile", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createAttribute({ entity_type: "case", key: "ward", label: "Ward", data_type: "text", choices: [], is_required: false });
    await world.api.createCase({ title: "A", description: "", project: null, assignee: null, tags: [], attributes: { ward: "4B" } });
    const { user } = renderApp(world.api, "/admin/fields");
    const row = (await screen.findByText("ward")).closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Remove" }));
    await within(row).findByRole("button", { name: "Delete field and 1 value" });
    await world.api.createCase({ title: "B", description: "", project: null, assignee: null, tags: [], attributes: { ward: "2A" } });
    await user.click(within(row).getByRole("button", { name: "Delete field and 1 value" }));
    expect(await within(row).findByRole("button", { name: "Delete field and 2 values" })).toBeInTheDocument();
    expect(within(row).getByText(/The number changed while you were deciding/)).toBeInTheDocument();
    expect(await world.api.listAttributes("case")).toHaveLength(1);
  });

  it("cancelling a removal keeps the field", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createAttribute({ entity_type: "case", key: "ward", label: "Ward", data_type: "text", choices: [], is_required: false });
    const remove = vi.spyOn(world.api, "removeAttribute");
    const { user } = renderApp(world.api, "/admin/fields");
    const row = (await screen.findByText("ward")).closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Remove" }));
    await user.click(await within(row).findByRole("button", { name: "Cancel" }));
    expect(remove).not.toHaveBeenCalled();
    expect(within(row).getByRole("button", { name: "Remove" })).toBeInTheDocument();
  });

  it("shows a removal failure on the row", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.createAttribute({ entity_type: "case", key: "ward", label: "Ward", data_type: "text", choices: [], is_required: false });
    vi.spyOn(world.api, "removeAttribute").mockRejectedValue(new ApiError("forbidden", "You don't have permission to do that.", { status: 403 }));
    const { user } = renderApp(world.api, "/admin/fields");
    const row = (await screen.findByText("ward")).closest("li")!;
    await user.click(within(row).getByRole("button", { name: "Remove" }));
    await user.click(await within(row).findByRole("button", { name: "Remove field" }));
    expect(await within(row).findByText("You don't have permission to do that.")).toBeInTheDocument();
  });

  it("names people and projects in the count", () => {
    expect(countOf(1, "user")).toBe("1 person");
    expect(countOf(3, "user")).toBe("3 people");
    expect(countOf(2, "project")).toBe("2 projects");
  });

  it("makes keys and parses options", () => {
    expect(keyFromLabel("Due date")).toBe("due_date");
    expect(keyFromLabel("  Résumé #2 ")).toBe("resume_2");
    expect(keyFromLabel("2nd opinion")).toBe("f_2nd_opinion");
    expect(parseChoices("A\nB, C\n\nA")).toEqual(["A", "B", "C"]);
  });
});
