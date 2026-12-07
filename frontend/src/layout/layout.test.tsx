import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/errors";
import { locationText, makeWorld, renderApp, signedIn } from "../test/utils";
import { SEARCH_DEBOUNCE_MS } from "./CaseSearch";

afterEach(() => vi.useRealTimers());

describe("navigation by role", () => {
  it.each([
    ["reader", false, false],
    ["creator", true, false],
    ["admin", true, true],
  ] as const)("%s: Create case=%s, Permissions=%s", async (role, create, permissions) => {
    const world = makeWorld();
    signedIn(world, role);
    const { user } = renderApp(world.api, "/");
    await screen.findByText(/Welcome back/);
    const nav = screen.getByRole("navigation", { name: "Main" });
    expect(within(nav).queryByRole("link", { name: /Create case/ }) !== null).toBe(create);
    await user.click(screen.getByRole("button", { name: /Account menu/ }));
    const menu = screen.getByRole("menu");
    expect(within(menu).getByRole("menuitem", { name: "Profile" })).toBeInTheDocument();
    expect(within(menu).queryByRole("menuitem", { name: "Permissions" }) !== null).toBe(permissions);
  });

  it("blocks Readers from the create page even by URL", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    renderApp(world.api, "/cases/new");
    expect(await screen.findByRole("heading", { name: "Not allowed" })).toBeInTheDocument();
  });

  it("the logo always returns to the dashboard", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    const { user } = renderApp(world.api, "/projects");
    await screen.findByRole("heading", { name: "Projects" });
    await user.click(screen.getByRole("link", { name: /Athena, go to your dashboard/ }));
    expect(locationText()).toBe("/");
  });

  it("Profile opens the user's own page and Sign out ends the session", async () => {
    const world = makeWorld();
    const id = signedIn(world, "reader");
    const { user } = renderApp(world.api, "/");
    await user.click(await screen.findByRole("button", { name: /Account menu/ }));
    await user.click(screen.getByRole("menuitem", { name: "Profile" }));
    await screen.findByRole("heading", { name: "Reed Reader" });
    expect(locationText()).toBe(`/users/${id}`);
    await user.click(screen.getByRole("button", { name: /Account menu/ }));
    await user.click(screen.getByRole("menuitem", { name: "Sign out" }));
    await screen.findByRole("heading", { name: "Sign in" });
    await expect(world.api.me()).rejects.toBeInstanceOf(ApiError);
  });

  it("closes the profile menu with Escape", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    const { user } = renderApp(world.api, "/");
    await user.click(await screen.findByRole("button", { name: /Account menu/ }));
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("the project selector opens a project page", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const p = await world.api.createProject({ name: "Cardiology", description: "", tags: [], attributes: {} });
    const { user } = renderApp(world.api, "/");
    const select = await screen.findByLabelText("Go to project");
    await waitFor(() => expect(select).not.toBeDisabled());
    await user.selectOptions(select, p.id);
    expect(await screen.findByRole("heading", { name: "Cardiology" })).toBeInTheDocument();
  });

  it("says so when projects can't load", async () => {
    const world = makeWorld();
    signedIn(world, "reader");
    vi.spyOn(world.api, "searchProjects").mockRejectedValue(new ApiError("server", "down"));
    renderApp(world.api, "/");
    expect(await screen.findByText("Projects unavailable")).toBeInTheDocument();
  });
});

describe("live case search", () => {
  async function setup() {
    const world = makeWorld();
    signedIn(world, "admin");
    const a = await world.api.createCase({ title: "Warfarin dosing", description: "", project: null, assignee: null, tags: [], attributes: {} });
    await world.api.createCase({ title: "Statin review", description: "warfarin interaction", project: null, assignee: null, tags: [], attributes: {} });
    return { world, a };
  }

  it("queries as you type and opens a result", async () => {
    const { world, a } = await setup();
    const search = vi.spyOn(world.api, "searchCases");
    const { user } = renderApp(world.api, "/");
    const input = await screen.findByRole("combobox", { name: "Search cases" });
    await user.type(input, "warf");
    const options = await screen.findAllByRole("option", { name: /Warfarin|Statin/ });
    expect(options.map((o) => o.textContent)).toEqual([expect.stringContaining("Warfarin dosing"), expect.stringContaining("Statin review")]);
    expect(search).toHaveBeenLastCalledWith({ q: "warf", limit: 10 }, expect.any(AbortSignal));
    await user.click(options[0]!);
    expect(locationText()).toBe(`/cases/${a.id}`);
    expect(input).toHaveValue("");
  });

  it("finds a case by its id", async () => {
    const { world, a } = await setup();
    const { user } = renderApp(world.api, "/");
    await user.type(await screen.findByRole("combobox", { name: "Search cases" }), a.id);
    expect(await screen.findByRole("option", { name: /C/ })).toHaveTextContent(a.id);
  });

  it("supports the keyboard", async () => {
    const { world } = await setup();
    const { user } = renderApp(world.api, "/");
    const input = await screen.findByRole("combobox", { name: "Search cases" });
    await user.type(input, "warf");
    await screen.findAllByRole("option", { name: /C/ });
    await user.keyboard("{ArrowDown}{ArrowDown}");
    expect(screen.getAllByRole("option", { name: /C/ })[1]).toHaveAttribute("aria-selected", "true");
    await user.keyboard("{Enter}");
    await screen.findByRole("heading", { name: "Statin review" });
  });

  it("aborts superseded requests and only sends one per pause", async () => {
    const { world } = await setup();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const search = vi.spyOn(world.api, "searchCases");
    renderApp(world.api, "/");
    const input = await screen.findByRole("combobox", { name: "Search cases" });
    fireEvent.change(input, { target: { value: "w" } });
    fireEvent.change(input, { target: { value: "wa" } });
    fireEvent.change(input, { target: { value: "war" } });
    await act(async () => {
      vi.advanceTimersByTime(SEARCH_DEBOUNCE_MS + 10);
    });
    await waitFor(() => expect(search).toHaveBeenCalledTimes(1));
    expect(search.mock.calls[0]![0]).toEqual({ q: "war", limit: 10 });
  });

  it("ignores answers that arrive after a newer query", async () => {
    const { world } = await setup();
    let releaseSlow: (v: never[]) => void = () => {};
    const real = world.api.searchCases.bind(world.api);
    vi.spyOn(world.api, "searchCases").mockImplementation((params) =>
      params.q === "sta" ? new Promise((resolve) => (releaseSlow = resolve as never)) : real(params),
    );
    const { user } = renderApp(world.api, "/");
    const input = await screen.findByRole("combobox", { name: "Search cases" });
    await user.type(input, "sta");
    await new Promise((r) => setTimeout(r, SEARCH_DEBOUNCE_MS + 20));
    await user.clear(input);
    await user.type(input, "warf");
    await screen.findAllByRole("option", { name: /C/ });
    releaseSlow([]);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.getAllByRole("option", { name: /C/ })).toHaveLength(2);
  });

  it("shows no-results and error states", async () => {
    const { world } = await setup();
    const { user } = renderApp(world.api, "/");
    const input = await screen.findByRole("combobox", { name: "Search cases" });
    await user.type(input, "zzzz");
    expect(await screen.findByText("No matching cases.")).toBeInTheDocument();
    vi.spyOn(world.api, "searchCases").mockRejectedValue(new ApiError("server", "Search is down."));
    await user.type(input, "z");
    expect(await screen.findByText("Search is down.")).toBeInTheDocument();
  });

  it("caps input length", async () => {
    const { world } = await setup();
    renderApp(world.api, "/");
    expect(await screen.findByRole("combobox", { name: "Search cases" })).toHaveAttribute("maxlength", "200");
  });
});
