import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { ApiError } from "../api/errors";
import type { Board, CaseSummary } from "../api/schemas";
import { makeWorld, renderApp, signedIn, type World } from "../test/utils";
import { NO_STEP_LABEL, findCard, withCardMoved } from "./ProjectBoard";

const blank = { description: "", assignee: null, tags: [] as string[], attributes: {} };

async function boardWorld(role: "admin" | "creator" | "reader" = "creator") {
  const world = makeWorld();
  signedIn(world, "admin");
  const flow = world.api.insertWorkflow();
  const [triage, review, approved] = flow.stepIds as [string, string, string];
  const project = await world.api.createProject({ name: "Cardiology", description: "", workflow: flow.id, tags: [], attributes: {} });
  const warfarin = await world.api.createCase({ ...blank, title: "Warfarin dosing", project: project.id, tags: [triage] });
  const statin = await walkTo(world, await world.api.createCase({ ...blank, title: "Statin review", project: project.id, tags: [triage] }), [review, approved]);
  signedIn(world, role);
  return { world, project, warfarin, statin, steps: { triage, review, approved } };
}

/** Moves a case forward through `stepIds` one at a time, as the review order requires (the signed-in user must be an Admin to reach the last step). */
async function walkTo(world: World, start: CaseSummary, stepIds: string[]) {
  let current = start;
  for (const stepId of stepIds) current = await world.api.moveCase(current.id, stepId, current.version);
  return current;
}

const lane = (name: string) => screen.getByRole("region", { name });

async function openBoard(world: World, projectId: string) {
  const utils = renderApp(world.api, `/projects/${projectId}`);
  await screen.findByRole("region", { name: "Triage" });
  return utils;
}

describe("project board", () => {
  it("shows one swim lane per step with each case in its step", async () => {
    const { world, project } = await boardWorld("reader");
    await openBoard(world, project.id);
    const lanes = screen.getAllByRole("region").map((r) => r.getAttribute("aria-labelledby"));
    expect(lanes.length).toBeGreaterThanOrEqual(3);
    expect(within(lane("Triage")).getByRole("link", { name: "Warfarin dosing" })).toBeInTheDocument();
    expect(within(lane("Approved")).getByRole("link", { name: "Statin review" })).toBeInTheDocument();
    expect(within(lane("Clinical review")).getByText("No cases")).toBeInTheDocument();
    expect(screen.getByText(/^Workflow:/)).toHaveTextContent("Workflow: Clinical workflow.");
  });

  it("gives Readers no way to move cards", async () => {
    const { world, project } = await boardWorld("reader");
    await openBoard(world, project.id);
    expect(screen.queryByRole("combobox", { name: /Move .* to/ })).toBeNull();
    const card = within(lane("Triage")).getByRole("link", { name: "Warfarin dosing" }).closest("li")!;
    expect(card).toHaveAttribute("draggable", "false");
  });

  it("moves a case with its Move to menu and records it", async () => {
    const { world, project, warfarin } = await boardWorld();
    const { user } = await openBoard(world, project.id);
    await user.selectOptions(screen.getByRole("combobox", { name: "Move Warfarin dosing to" }), "Clinical review");
    await waitFor(() => expect(within(lane("Clinical review")).getByRole("link", { name: "Warfarin dosing" })).toBeInTheDocument());
    expect(within(lane("Triage")).queryByRole("link", { name: "Warfarin dosing" })).toBeNull();
    expect(await screen.findByText('Moved "Warfarin dosing" to Clinical review.')).toBeInTheDocument();
    const saved = await world.api.getCase(warfarin.id);
    expect(saved.tags.map((t) => t.name)).toEqual(["Clinical review"]);
    expect(saved.version).toBe(warfarin.version + 1);
  });

  it("moves a case by dragging the card to another lane", async () => {
    const { world, project, warfarin, steps } = await boardWorld();
    const move = vi.spyOn(world.api, "moveCase");
    await openBoard(world, project.id);
    const card = within(lane("Triage")).getByRole("link", { name: "Warfarin dosing" }).closest("li")!;
    expect(card).toHaveAttribute("draggable", "true");
    fireEvent.dragStart(card);
    fireEvent.dragOver(lane("Clinical review"));
    expect(lane("Clinical review")).toHaveClass("is-drop-target");
    fireEvent.drop(lane("Clinical review"));
    await waitFor(() => expect(within(lane("Clinical review")).getByRole("link", { name: "Warfarin dosing" })).toBeInTheDocument());
    expect(move).toHaveBeenCalledWith(warfarin.id, steps.review, warfarin.version);
  });

  it("ignores a drop on the lane the card is already in", async () => {
    const { world, project } = await boardWorld();
    const move = vi.spyOn(world.api, "moveCase");
    await openBoard(world, project.id);
    const card = within(lane("Triage")).getByRole("link", { name: "Warfarin dosing" }).closest("li")!;
    fireEvent.dragStart(card);
    fireEvent.drop(lane("Triage"));
    expect(move).not.toHaveBeenCalled();
  });

  it("puts the card back and refreshes when someone else changed the case", async () => {
    const { world, project, warfarin } = await boardWorld();
    const { user } = await openBoard(world, project.id);
    // Someone else edits the case after the board loaded.
    await world.api.updateCase(warfarin.id, { title: "Warfarin dosing (edited)", expected_version: warfarin.version });
    await user.selectOptions(screen.getByRole("combobox", { name: "Move Warfarin dosing to" }), "Approved");
    expect(await screen.findByText(/was changed by someone else, so it was not moved/)).toBeInTheDocument();
    await waitFor(() => expect(within(lane("Triage")).getByRole("link", { name: "Warfarin dosing (edited)" })).toBeInTheDocument());
    expect((await world.api.getCase(warfarin.id)).tags.map((t) => t.name)).toEqual(["Triage"]);
  });

  it("puts the card back and explains any other failure", async () => {
    const { world, project } = await boardWorld();
    vi.spyOn(world.api, "moveCase").mockRejectedValue(new ApiError("forbidden", "Only Admins can apply tags from this category.", { status: 403 }));
    const { user } = await openBoard(world, project.id);
    await user.selectOptions(screen.getByRole("combobox", { name: "Move Warfarin dosing to" }), "Approved");
    expect(await screen.findByText("Only Admins can apply tags from this category.")).toBeInTheDocument();
    expect(within(lane("Triage")).getByRole("link", { name: "Warfarin dosing" })).toBeInTheDocument();
  });

  it("collects cases without a step in a leading lane you can't drop into", async () => {
    const { world, project } = await boardWorld("admin");
    await world.api.createCase({ ...blank, title: "Unsorted", project: project.id });
    const { user } = await openBoard(world, project.id);
    const noStep = lane(NO_STEP_LABEL);
    expect(within(noStep).getByRole("link", { name: "Unsorted" })).toBeInTheDocument();
    const options = within(screen.getByRole("combobox", { name: "Move Warfarin dosing to" })).getAllByRole("option");
    expect(options.map((o) => o.textContent)).toEqual(["Move to…", "Clinical review", "Approved"]);
    await user.selectOptions(screen.getByRole("combobox", { name: "Move Unsorted to" }), "Triage");
    await waitFor(() => expect(within(lane("Triage")).getByRole("link", { name: "Unsorted" })).toBeInTheDocument());
  });

  it("shows the board's load error with a retry", async () => {
    const { world, project } = await boardWorld("reader");
    vi.spyOn(world.api, "getBoard").mockRejectedValueOnce(new ApiError("server", "The server had a problem."));
    renderApp(world.api, `/projects/${project.id}`);
    expect(await screen.findByText("The server had a problem.")).toBeInTheDocument();
  });
});

describe("board helpers", () => {
  const card = (id: string): CaseSummary => ({ id, title: id, project: null, assignee: null, created_at: "t", updated_at: "t", version: 1, tags: [] });
  const step = (id: string) => ({ id, name: id, color: "#000000", description: "", position: 0, is_active: true, requires_admin: false, category: null });
  const board: Board = {
    project: { id: "P1", name: "P" },
    workflow: { id: "G1", name: "W" },
    columns: [
      { step: step("A"), total: 2, cases: [card("C1"), card("C2")] },
      { step: step("B"), total: 0, cases: [] },
    ],
  };

  it("finds a card and its lane", () => {
    expect(findCard(board, "C2")).toEqual({ from: 0, card: card("C2") });
    expect(findCard(board, "nope")).toBeNull();
  });

  it("moves a card to the top of the target lane and keeps totals right", () => {
    const moved = withCardMoved(board, "C2", "B");
    expect(moved.columns.map((c) => [c.total, c.cases.map((x) => x.id)])).toEqual([
      [1, ["C1"]],
      [1, ["C2"]],
    ]);
    expect(board.columns[0]!.cases).toHaveLength(2); // the original is untouched
  });

  it("uses the saved card when given and ignores unknown cards", () => {
    const saved = { ...card("C1"), version: 2 };
    expect(withCardMoved(board, "C1", "B", saved).columns[1]!.cases[0]).toEqual(saved);
    expect(withCardMoved(board, "nope", "B")).toBe(board);
  });
});

describe("adding existing cases from the project page", () => {
  it("finds a case and adds it to the project's board", async () => {
    const { world, project } = await boardWorld();
    const loose = await world.api.createCase({ ...blank, title: "Loose DPYD check", project: null });
    const { user } = await openBoard(world, project.id);
    await user.click(screen.getByRole("button", { name: "Add existing cases" }));
    await user.type(screen.getByLabelText(/Find a case to add/), "dpyd");
    await user.click(await screen.findByRole("button", { name: "Add Loose DPYD check to Cardiology" }));
    expect(await screen.findByText('Added "Loose DPYD check" to Cardiology.')).toBeInTheDocument();
    await waitFor(() => expect(within(lane(NO_STEP_LABEL)).getByRole("link", { name: "Loose DPYD check" })).toBeInTheDocument());
    expect((await world.api.getCase(loose.id)).project?.id).toBe(project.id);
  });

  it("marks cases already in the project and offers to move others", async () => {
    const { world, project } = await boardWorld("admin");
    const other = await world.api.createProject({ name: "Oncology", description: "", workflow: world.api.insertWorkflow().id, tags: [], attributes: {} });
    await world.api.createCase({ ...blank, title: "Warfarin elsewhere", project: other.id });
    const { user } = await openBoard(world, project.id);
    await user.click(screen.getByRole("button", { name: "Add existing cases" }));
    await user.type(screen.getByLabelText(/Find a case to add/), "warfarin");
    const results = await screen.findByRole("list", { name: "Matching cases" });
    const here = within(results).getByRole("link", { name: "Warfarin dosing" }).closest("li")!;
    expect(within(here).getByText("In this project")).toBeInTheDocument();
    const elsewhere = within(results).getByRole("link", { name: "Warfarin elsewhere" }).closest("li")!;
    expect(within(elsewhere).getByRole("button", { name: /Add Warfarin elsewhere/ })).toHaveTextContent("Move here");
    expect(within(elsewhere).getByText("(now in Oncology)")).toBeInTheDocument();
  });

  it("explains a failed add", async () => {
    const { world, project } = await boardWorld();
    await world.api.createCase({ ...blank, title: "Loose", project: null });
    vi.spyOn(world.api, "updateCase").mockRejectedValue(new ApiError("conflict", "This case was changed by someone else.", { status: 409, code: "stale_version" }));
    const { user } = await openBoard(world, project.id);
    await user.click(screen.getByRole("button", { name: "Add existing cases" }));
    await user.type(screen.getByLabelText(/Find a case to add/), "loose");
    await user.click(await screen.findByRole("button", { name: "Add Loose to Cardiology" }));
    expect(await screen.findByText("This case was changed by someone else.")).toBeInTheDocument();
  });

  it("is not offered to Readers", async () => {
    const { world, project } = await boardWorld("reader");
    await openBoard(world, project.id);
    expect(screen.queryByRole("button", { name: "Add existing cases" })).toBeNull();
  });
});

describe("project form workflow", () => {
  it("requires a review workflow and tells Admins where to create one", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    const { user } = renderApp(world.api, "/projects/new");
    expect(await screen.findByText(/Every project needs a review workflow/)).toBeInTheDocument();
    const notice = screen.getByRole("alert");
    expect(within(notice).getByRole("link", { name: "Tags & review steps" })).toHaveAttribute("href", "/admin/tags");
    expect(screen.getByRole("button", { name: "Create project" })).toBeDisabled();
    await user.click(within(notice).getByRole("link", { name: "Tags & review steps" }));
    expect(await screen.findByRole("heading", { name: /Tags/ })).toBeInTheDocument();
  });

  it("lists only usable workflows and refuses to save without one", async () => {
    const world = makeWorld();
    signedIn(world, "admin");
    world.api.insertWorkflow("Second opinion", ["Requested", "Given"]);
    world.api.insertWorkflow();
    await world.api.createCategory({ name: "Specialty", exclusive: false, restricted: false, applies_to_cases: true, applies_to_users: false, applies_to_projects: false });
    const { user } = renderApp(world.api, "/projects/new");
    const select = await screen.findByLabelText(/^Review workflow/);
    const names = within(select).getAllByRole("option").map((o) => o.textContent);
    expect(names).toEqual(["Choose a workflow", "Second opinion (Requested → Given)", "Clinical workflow (Triage → Clinical review → Approved)"]);
    await user.type(screen.getByLabelText(/^Name/), "Renal");
    await user.click(screen.getByRole("button", { name: "Create project" }));
    expect(await screen.findByText("Choose a review workflow.")).toBeInTheDocument();
    await user.selectOptions(select, "Second opinion (Requested → Given)");
    await user.click(screen.getByRole("button", { name: "Create project" }));
    expect(await screen.findByRole("region", { name: "Requested" })).toBeInTheDocument();
  });

  it("lets Admins switch a project to another workflow", async () => {
    const { world, project } = await boardWorld("admin");
    world.api.insertWorkflow("Second opinion", ["Requested", "Given"]);
    const { user } = renderApp(world.api, `/projects/${project.id}/edit`);
    const select = await screen.findByLabelText(/^Review workflow/);
    expect(select).toHaveValue((await world.api.getProject(project.id)).workflow.id);
    await user.selectOptions(select, "Second opinion (Requested → Given)");
    await user.click(screen.getByRole("button", { name: "Save changes" }));
    expect(await screen.findByRole("region", { name: "Given" })).toBeInTheDocument();
    // Cases keep their old step, which isn't part of this workflow.
    expect(within(lane(NO_STEP_LABEL)).getByRole("link", { name: "Warfarin dosing" })).toBeInTheDocument();
  });
});

describe("board helpers: the no-step lane", () => {
  it("drops the no-step lane once its last card moves out", () => {
    const c = { id: "C1", title: "C1", project: null, assignee: null, created_at: "t", updated_at: "t", version: 1, tags: [] };
    const step = { id: "A", name: "A", color: "#000000", description: "", position: 0, is_active: true, requires_admin: false, category: null };
    const board: Board = { project: { id: "P1", name: "P" }, workflow: { id: "G1", name: "W" }, columns: [{ step: null, total: 1, cases: [c] }, { step, total: 0, cases: [] }] };
    expect(withCardMoved(board, "C1", "A").columns.map((col) => col.step?.id ?? null)).toEqual(["A"]);
  });
});
