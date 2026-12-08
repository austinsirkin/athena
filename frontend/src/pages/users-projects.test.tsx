import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/errors";
import { locationText, makeWorld, renderApp, signedIn } from "../test/utils";
import { validateAvatarFile } from "./UserPages";

describe("user pages", () => {
  it("shows a user's profile and current cases", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.updateUser(world.reader.id, { bio: "Pharmacist.", notes: "Night shift." });
    await world.api.createCase({ title: "Assigned to Reed", description: "", project: null, assignee: world.reader.id, tags: [], attributes: {} });
    renderApp(world.api, `/users/${world.reader.id}`);
    await screen.findByRole("heading", { name: "Reed Reader" });
    expect(screen.getByText("Pharmacist.")).toBeInTheDocument();
    expect(screen.getByText("Night shift.")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Assigned to Reed" })).toBeInTheDocument();
  });

  it("hides admin notes and email from other users", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    await world.api.updateUser(world.creator.id, { notes: "Secret note" });
    signedIn(world, "reader");
    renderApp(world.api, `/users/${world.creator.id}`);
    await screen.findByRole("heading", { name: "Cora Creator" });
    expect(screen.queryByText("Secret note")).toBeNull();
    expect(screen.queryByText(/cora@example.com/)).toBeNull();
    expect(screen.queryByRole("link", { name: /Update user|Edit profile/ })).toBeNull();
  });

  it("lets users edit their own name and bio only", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    const { user } = renderApp(world.api, `/users/${world.reader.id}/edit`);
    const name = await screen.findByLabelText(/^Name/);
    expect(screen.queryByLabelText(/^Email/)).toBeNull();
    expect(screen.queryByLabelText(/Admin notes/)).toBeNull();
    await user.clear(name);
    await user.type(name, "Reed R.");
    await user.type(screen.getByLabelText("Bio"), "Hello");
    const update = vi.spyOn(world.api, "updateUser");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByRole("heading", { name: "Reed R." });
    expect(update).toHaveBeenCalledWith(world.reader.id, { name: "Reed R.", bio: "Hello" });
    // Top nav reflects the new name.
    expect(screen.getByRole("button", { name: "Account menu for Reed R." })).toBeInTheDocument();
  });

  it("sends non-admins away from someone else's edit page", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    renderApp(world.api, `/users/${world.reader.id}/edit`);
    await screen.findByRole("heading", { name: "Reed Reader" });
    expect(locationText()).toBe(`/users/${world.reader.id}`);
  });

  it("lets Admins edit every field except the id", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, `/users/${world.reader.id}/edit`);
    expect(await screen.findByText(world.reader.id)).toBeInTheDocument();
    const email = screen.getByLabelText(/^Email/);
    await user.clear(email);
    await user.type(email, "bad");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(screen.getByText(/valid email/)).toBeInTheDocument();
    await user.clear(email);
    await user.type(email, "reed.new@example.com");
    await user.type(screen.getByLabelText(/Admin notes/), "Prefers mornings");
    await user.click(screen.getByLabelText("Account active"));
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByRole("heading", { name: "Reed Reader" });
    expect(await world.api.getUser(world.reader.id)).toMatchObject({ email: "reed.new@example.com", notes: "Prefers mornings", is_active: false });
  });

  it("shows a duplicate email error from the server", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, `/users/${world.reader.id}/edit`);
    const email = await screen.findByLabelText(/^Email/);
    await user.clear(email);
    await user.type(email, "cora@example.com");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByText("An account with this email already exists.")).toBeInTheDocument();
  });

  it("validates avatar files before upload and reports server rejections", async () => {
    expect(validateAvatarFile(new File(["x"], "a.gif", { type: "image/gif" }))).toMatch(/PNG/);
    expect(validateAvatarFile(new File([new Uint8Array(5 * 1024 * 1024 + 1)], "a.png", { type: "image/png" }))).toMatch(/5 MB/);
    expect(validateAvatarFile(new File([], "a.png", { type: "image/png" }))).toMatch(/empty/);
    expect(validateAvatarFile(new File(["x"], "a.png", { type: "image/png" }))).toBeUndefined();

    const world = makeWorld();
    signedIn(world, "reader");
    vi.spyOn(world.api, "uploadAvatar").mockRejectedValue(new ApiError("validation", "Bad", { fieldErrors: { image: ["That image is corrupt."] } }));
    const { user } = renderApp(world.api, `/users/${world.reader.id}/edit`);
    const input = (await screen.findByText("Upload icon")).querySelector("input")!;
    await user.upload(input, new File(["x"], "me.png", { type: "image/png" }));
    expect(await screen.findByText("That image is corrupt.")).toBeInTheDocument();
  });

  it("uploads an avatar and shows it", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    const { user, container } = renderApp(world.api, `/users/${world.reader.id}/edit`);
    const input = (await screen.findByText("Upload icon")).querySelector("input")!;
    await user.upload(input, new File(["x"], "me.png", { type: "image/png" }));
    await waitFor(() => expect(container.querySelector("img.avatar")).not.toBeNull());
    expect(screen.getByRole("button", { name: "Remove icon" })).toBeInTheDocument();
  });

  it("falls back to initials when the avatar fails to load", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    await world.api.uploadAvatar(world.reader.id, new Blob(["x"], { type: "image/png" }));
    const { container } = renderApp(world.api, `/users/${world.reader.id}`);
    await screen.findByRole("heading", { name: "Reed Reader" });
    const img = container.querySelector("main img.avatar")!;
    img.dispatchEvent(new Event("error"));
    await waitFor(() => expect(container.querySelector("main img.avatar")).toBeNull());
  });

  it("shows Not found for an unknown user", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    renderApp(world.api, "/users/U0000000000");
    expect(await screen.findByRole("heading", { name: "Not found" })).toBeInTheDocument();
  });

  it("searches people", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    const { user } = renderApp(world.api, "/users");
    await screen.findByRole("link", { name: "Ada Admin" });
    await user.type(screen.getByLabelText(/Search people/), "cora");
    await waitFor(() => expect(screen.queryByRole("link", { name: "Ada Admin" })).toBeNull());
    expect(screen.getByRole("link", { name: "Cora Creator" })).toBeInTheDocument();
  });
});

describe("project pages", () => {
  it("lets Admins create, edit, manage members of and delete a project", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    world.api.insertWorkflow();
    const { user } = renderApp(world.api, "/projects");
    await user.click(await screen.findByRole("link", { name: "New project" }));
    await user.click(await screen.findByRole("button", { name: "Create project" }));
    expect(screen.getByText("Enter a name.")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^Name/), "Cardiology");
    await user.type(screen.getByLabelText("Description"), "Heart things.");
    await user.click(screen.getByRole("button", { name: "Create project" }));
    await screen.findByRole("heading", { name: "Cardiology" });

    await waitFor(() => expect(screen.getByLabelText("Add member")).toBeEnabled());
    await user.selectOptions(screen.getByLabelText("Add member"), world.reader.id);
    await user.click(screen.getByRole("button", { name: "Add" }));
    const members = await screen.findByRole("link", { name: "Reed Reader" });
    await user.click(within(members.closest("li")!).getByRole("button", { name: "Remove Reed Reader" }));
    await waitFor(() => expect(screen.queryByRole("link", { name: "Reed Reader" })).toBeNull());

    await user.click(screen.getByRole("link", { name: "Update project" }));
    const name = await screen.findByLabelText(/^Name/);
    await user.clear(name);
    await user.type(name, "Cardiology East");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    await screen.findByRole("heading", { name: "Cardiology East" });

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete project" }));
    await screen.findByRole("heading", { name: "Projects" });
    expect(await world.api.searchProjects()).toHaveLength(0);
  });

  it("explains why a project with cases can't be deleted", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const p = await world.api.createProject({ name: "Busy", description: "", workflow: world.api.insertWorkflow().id, tags: [], attributes: {} });
    await world.api.createCase({ title: "In busy", description: "", project: p.id, assignee: null, tags: [], attributes: {} });
    const { user } = renderApp(world.api, `/projects/${p.id}`);
    expect(await screen.findByRole("link", { name: "In busy" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Delete project" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Move or delete this project's cases first.");
  });

  it("gives Readers a read-only project page", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const p = await world.api.createProject({ name: "Read me", description: "", workflow: world.api.insertWorkflow().id, tags: [], attributes: {} });
    signedIn(world, "reader");
    renderApp(world.api, `/projects/${p.id}`);
    await screen.findByRole("heading", { name: "Read me" });
    expect(screen.queryByRole("link", { name: "Update project" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Delete" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Create case here" })).toBeNull();
  });

  it("blocks non-Admins from the project editor", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    renderApp(world.api, "/projects/new");
    expect(await screen.findByRole("heading", { name: "Not allowed" })).toBeInTheDocument();
  });
});
