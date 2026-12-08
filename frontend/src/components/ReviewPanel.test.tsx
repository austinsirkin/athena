import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/errors";
import type { ReviewStatus } from "../api/schemas";
import { makeWorld, renderApp, signedIn } from "../test/utils";
import { advanceLabel, reviewSummary } from "./ReviewPanel";

const tag = (name: string) => ({ id: `T${name}`, name, color: "#000000", description: "", position: 0, is_active: true, requires_admin: false, category: null });
const status = (overrides: Partial<ReviewStatus>): ReviewStatus => ({
  workflow: { id: "G1", name: "Review" },
  step: tag("Triage"),
  next_step: tag("Clinical review"),
  complete: false,
  next_needs_admin: false,
  can_advance: true,
  ...overrides,
});

describe("review wording", () => {
  it("describes each state", () => {
    expect(reviewSummary(status({}))).toBe('At "Triage". Next: "Clinical review".');
    expect(reviewSummary(status({ step: null, next_step: tag("Triage") }))).toBe('Not started. First step: "Triage".');
    expect(reviewSummary(status({ step: tag("Clinical review"), next_step: tag("Approved"), next_needs_admin: true }))).toBe('At "Clinical review", waiting for an Admin to approve.');
    expect(reviewSummary(status({ step: tag("Approved"), next_step: null, complete: true }))).toBe('Complete: approved at "Approved".');
  });

  it("offers the next move only when the viewer may make it", () => {
    expect(advanceLabel(status({}))).toBe("Move to Clinical review");
    expect(advanceLabel(status({ next_step: tag("Approved"), next_needs_admin: true }))).toBe("Approve (move to Approved)");
    expect(advanceLabel(status({ can_advance: false }))).toBeNull();
    expect(advanceLabel(status({ next_step: null, complete: true, can_advance: false }))).toBeNull();
  });
});

async function caseWorld() {
  const world = makeWorld();
  signedIn(world, "admin");
  const flow = world.api.insertWorkflow();
  const project = await world.api.createProject({ name: "Cardiology", description: "", workflow: flow.id, tags: [], attributes: {} });
  const c = await world.api.createCase({ title: "Chest pain", description: "", project: project.id, assignee: null, tags: [flow.stepIds[0]!], attributes: {} });
  return { world, c };
}

describe("case page review panel", () => {
  it("lets a Creator move the case on, then waits for an Admin", async () => {
    const { world, c } = await caseWorld();
    signedIn(world, "creator");
    const { user } = renderApp(world.api, `/cases/${c.id}`);
    await user.click(await screen.findByRole("button", { name: "Move to Clinical review" }));
    expect(await screen.findByText(/waiting for an Admin to approve/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Approve/ })).toBeNull();
  });

  it("lets an Admin approve, and then shows the case complete", async () => {
    const { world, c } = await caseWorld();
    await world.api.moveCase(c.id, world.api.insertWorkflow().stepIds[1]!, c.version);
    const { user } = renderApp(world.api, `/cases/${c.id}`);
    await user.click(await screen.findByRole("button", { name: "Approve (move to Approved)" }));
    expect(await screen.findByText(/Complete: approved at "Approved"/)).toBeInTheDocument();
  });

  it("gives Readers the status without a button", async () => {
    const { world, c } = await caseWorld();
    signedIn(world, "reader");
    renderApp(world.api, `/cases/${c.id}`);
    expect(await screen.findByText(/At "Triage"/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Move to|Approve/ })).toBeNull();
  });

  it("explains a refused move", async () => {
    const { world, c } = await caseWorld();
    vi.spyOn(world.api, "moveCase").mockRejectedValue(new ApiError("conflict", "Someone else changed this case.", { status: 409, code: "stale_version" }));
    const { user } = renderApp(world.api, `/cases/${c.id}`);
    await user.click(await screen.findByRole("button", { name: "Move to Clinical review" }));
    await waitFor(() => expect(screen.getByText("Someone else changed this case.")).toBeInTheDocument());
  });

  it("asks for a project when the case has none", async () => {
    const world = makeWorld();
    signedIn(world, "creator");
    const c = await world.api.createCase({ title: "Loose", description: "", project: null, assignee: null, tags: [], attributes: {} });
    renderApp(world.api, `/cases/${c.id}`);
    expect(await screen.findByText("Add the case to a project to start its review.")).toBeInTheDocument();
  });
});
