import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/errors";
import { MockApi } from "../api/mock/MockApi";
import { PASSWORD, locationText, makeWorld, renderApp } from "../test/utils";

describe("sign in", () => {
  it("sends signed-out visitors to sign in, then back where they were going", async () => {
    const world = makeWorld();
    const { user } = renderApp(world.api, "/cases");
    await screen.findByRole("heading", { name: "Sign in" });
    expect(locationText()).toBe("/login?next=%2Fcases");
    await user.type(screen.getByLabelText(/Email/), "reed@example.com");
    await user.type(screen.getByLabelText(/Password/), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByRole("heading", { name: "Cases" });
    expect(locationText()).toBe("/cases");
  });

  it("checks fields before calling the server", async () => {
    const world = makeWorld();
    const login = vi.spyOn(world.api, "login");
    const { user } = renderApp(world.api, "/login");
    await user.click(await screen.findByRole("button", { name: "Sign in" }));
    expect(screen.getByText("Enter your email address.")).toBeInTheDocument();
    expect(screen.getByText("Enter your password.")).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Email/), "not-an-email");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(screen.getByText(/valid email/)).toBeInTheDocument();
    expect(login).not.toHaveBeenCalled();
  });

  it("shows the server's error and clears the password", async () => {
    const world = makeWorld();
    const { user } = renderApp(world.api, "/login");
    await user.type(await screen.findByLabelText(/Email/), "reed@example.com");
    await user.type(screen.getByLabelText(/Password/), "wrong-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Email or password is incorrect.");
    expect(screen.getByLabelText(/Password/)).toHaveValue("");
  });

  it("explains throttling and network failures", async () => {
    const world = makeWorld();
    vi.spyOn(world.api, "login")
      .mockRejectedValueOnce(new ApiError("throttled", "Too many attempts. Try again in a minute.", { status: 429, code: "locked_out" }))
      .mockRejectedValueOnce(new ApiError("network", ""));
    const { user } = renderApp(world.api, "/login");
    await user.type(await screen.findByLabelText(/Email/), "reed@example.com");
    await user.type(screen.getByLabelText(/Password/), "x");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Too many attempts");
    await user.type(screen.getByLabelText(/Password/), "x");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent("Can't reach the server"));
  });

  it("ignores an off-site next parameter", async () => {
    const world = makeWorld();
    const { user } = renderApp(world.api, "/login?next=%2F%2Fevil.example");
    await user.type(await screen.findByLabelText(/Email/), "reed@example.com");
    await user.type(screen.getByLabelText(/Password/), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    await screen.findByText(/Welcome back/);
    expect(locationText()).toBe("/");
  });

  it("falls back to sign-in when the session check fails", async () => {
    const world = makeWorld();
    vi.spyOn(world.api, "me").mockRejectedValue(new ApiError("server", "boom"));
    renderApp(world.api, "/");
    expect(await screen.findByText(/couldn't check your session/)).toBeInTheDocument();
  });
});

describe("sign up", () => {
  it("makes the very first account an Admin", async () => {
    const api = new MockApi();
    const { user } = renderApp(api, "/signup");
    await user.type(await screen.findByLabelText(/Full name/), "First Person");
    await user.type(screen.getByLabelText(/Work email/), "first@example.com");
    await user.type(screen.getByLabelText(/^Password/), PASSWORD);
    await user.type(screen.getByLabelText(/Confirm password/), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Create account" }));
    await screen.findByText(/Welcome back, First/);
    // Admin-only navigation is visible.
    expect(screen.getByRole("link", { name: "Permissions" })).toBeInTheDocument();
  });

  it("validates every field and the password confirmation", async () => {
    const api = new MockApi();
    const signup = vi.spyOn(api, "signup");
    const { user } = renderApp(api, "/signup");
    await user.type(await screen.findByLabelText(/Full name/), "<script>");
    await user.type(screen.getByLabelText(/Work email/), "bad@");
    await user.type(screen.getByLabelText(/^Password/), "short");
    await user.type(screen.getByLabelText(/Confirm password/), "different");
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(screen.getByText(/can't contain < or >/)).toBeInTheDocument();
    expect(screen.getByText(/valid email/)).toBeInTheDocument();
    expect(screen.getByText(/at least 12/)).toBeInTheDocument();
    expect(screen.getByText("Passwords don't match.")).toBeInTheDocument();
    expect(signup).not.toHaveBeenCalled();
  });

  it("shows a taken email on the email field", async () => {
    const world = makeWorld();
    const { user } = renderApp(world.api, "/signup");
    await user.type(await screen.findByLabelText(/Full name/), "Dup");
    await user.type(screen.getByLabelText(/Work email/), "reed@example.com");
    await user.type(screen.getByLabelText(/^Password/), PASSWORD);
    await user.type(screen.getByLabelText(/Confirm password/), PASSWORD);
    await user.click(screen.getByRole("button", { name: "Create account" }));
    expect(await screen.findAllByText("An account with this email already exists.")).toHaveLength(2);
    expect(screen.getByLabelText(/Work email/)).toHaveAttribute("aria-invalid", "true");
  });
});
