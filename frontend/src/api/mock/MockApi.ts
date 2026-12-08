/**
 * In-memory `AthenaApi` that follows the backend's documented rules
 * (docs/data-model.md): role checks, first sign-up becomes Admin, the last
 * Admin can't be demoted, optimistic locking with `expected_version`,
 * exclusive review-step categories, restricted categories and required
 * custom fields. Used by component tests and by `npm run dev:mock`.
 *
 * It is a development stand-in, not a security boundary: passwords are kept
 * in memory as plain strings and nothing is persisted.
 */
import type {
  AthenaApi,
  AttributeInput,
  AttributePatch,
  CaseInput,
  CasePatch,
  CaseSearchParams,
  LoginInput,
  ProjectInput,
  ProjectPatch,
  SignupInput,
  TagCategoryInput,
  TagCategoryPatch,
  TagInput,
  TagPatch,
  UserPatch,
  UserSearchParams,
} from "../client";
import { ApiError, fallbackMessage, type FieldErrors } from "../errors";
import type {
  AttributeDefinition,
  Attributes,
  AuditEvent,
  Board,
  Case,
  CaseSummary,
  EntityType,
  Me,
  Project,
  Role,
  Tag,
  TagCategory,
  User,
  UserRef,
} from "../schemas";
import { categoryAppliesTo, isReviewWorkflow } from "../schemas";
import { newPublicId } from "./ids";

const ROLE_RANK: Record<Role, number> = { reader: 0, creator: 1, admin: 2 };
const EMAIL_RE = /^[^\s@<>()[\]\\,;:"]+@[^\s@<>()[\]\\,;:"]+\.[^\s@<>()[\]\\,;:"]{2,}$/;

interface StoredUser extends Omit<User, "email" | "notes" | "attributes"> {
  email: string;
  notes: string;
  attributes: Attributes;
  version: number;
  password: string;
  avatar: string | null;
}

interface StoredCase extends Omit<Case, "permissions" | "tags"> {
  tagIds: string[];
}

interface StoredProject extends Omit<Project, "tags" | "members" | "workflow"> {
  members: UserRef[];
  tagIds: string[];
  workflowId: string;
}

interface StoredTag extends Omit<Tag, "category"> {
  categoryId: string | null;
}

interface StoredCategory extends Omit<TagCategory, "tags"> {}

interface AuditRecord extends AuditEvent {
  entity: EntityType;
  entityId: string;
}

export interface DeletionLogEntry {
  caseId: string;
  deletedBy: string;
  at: string;
}

export interface MockApiOptions {
  /** Artificial latency in ms for every call (0 in tests). */
  latency?: number;
  now?: () => Date;
}

const validation = (fieldErrors: FieldErrors, message = fallbackMessage("validation")) =>
  new ApiError("validation", message, { status: 400, code: "invalid", fieldErrors });
const notFound = () => new ApiError("not_found", fallbackMessage("not_found"), { status: 404 });
const forbidden = () => new ApiError("forbidden", fallbackMessage("forbidden"), { status: 403 });
const conflict = (code: string, message: string) =>
  new ApiError("conflict", message, { status: 409, code });

const clone = <T>(value: T): T => structuredClone(value);

export const APPROVE_DENIED = "Only an Admin can approve a case (move it to the last step).";
export const REOPEN_DENIED = "Only an Admin can reopen a completed case.";

export class MockApi implements AthenaApi {
  private users = new Map<string, StoredUser>();
  private cases = new Map<string, StoredCase>();
  private projects = new Map<string, StoredProject>();
  private tags = new Map<string, StoredTag>();
  private categories = new Map<string, StoredCategory>();
  private attributes = new Map<string, AttributeDefinition>();
  private audit: AuditRecord[] = [];
  readonly deletionLog: DeletionLogEntry[] = [];
  private sessionUserId: string | null = null;
  private readonly latency: number;
  private readonly now: () => Date;

  constructor(options: MockApiOptions = {}) {
    this.latency = options.latency ?? 0;
    this.now = options.now ?? (() => new Date());
  }

  // ---------------------------------------------------------------- helpers

  private async delay(): Promise<void> {
    if (this.latency > 0) await new Promise((resolve) => setTimeout(resolve, this.latency));
  }

  private lastTime = 0;

  /** Strictly increasing timestamps, so "most recent" ordering is deterministic. */
  private timestamp(): string {
    const time = Math.max(this.now().getTime(), this.lastTime + 1);
    this.lastTime = time;
    return new Date(time).toISOString();
  }

  private actor(): StoredUser {
    const user = this.sessionUserId ? this.users.get(this.sessionUserId) : undefined;
    if (!user || !user.is_active) {
      this.sessionUserId = null;
      throw new ApiError("unauthenticated", fallbackMessage("unauthenticated"), { status: 401 });
    }
    return user;
  }

  private require(role: Role): StoredUser {
    const user = this.actor();
    if (ROLE_RANK[user.role] < ROLE_RANK[role]) throw forbidden();
    return user;
  }

  private ref(user: StoredUser): UserRef {
    return { id: user.id, name: user.name };
  }

  private record(entity: EntityType, entityId: string, action: string, version: number | null, changes: AuditEvent["changes"] = {}) {
    const actor = this.sessionUserId ? this.users.get(this.sessionUserId) : undefined;
    this.audit.push({
      entity,
      entityId,
      action,
      actor: actor ? this.ref(actor) : null,
      occurred_at: this.timestamp(),
      version,
      changes,
    });
  }

  private recordTagChanges(entity: EntityType, id: string, before: string[], after: string[], version: number) {
    for (const tagId of before.filter((t) => !after.includes(t)))
      this.record(entity, id, "untagged", version, { name: this.tags.get(tagId)?.name ?? tagId, tag: tagId });
    for (const tagId of after.filter((t) => !before.includes(t)))
      this.record(entity, id, "tagged", version, { name: this.tags.get(tagId)?.name ?? tagId, tag: tagId });
  }

  private toTag(tag: StoredTag): Tag {
    const category = tag.categoryId ? this.categories.get(tag.categoryId) : undefined;
    const { categoryId: _ignored, ...rest } = tag;
    return clone({
      ...rest,
      category: category ? { id: category.id, name: category.name, exclusive: category.exclusive } : null,
    });
  }

  private tagsFor(ids: string[]): Tag[] {
    return ids.flatMap((id) => {
      const tag = this.tags.get(id);
      return tag ? [this.toTag(tag)] : [];
    });
  }

  /** A user as the current viewer may see them (PII hidden unless self or Admin). */
  private toUser(user: StoredUser): User {
    const viewer = this.sessionUserId ? this.users.get(this.sessionUserId) : undefined;
    const admin = viewer?.role === "admin";
    const self = viewer?.id === user.id;
    return clone({
      id: user.id,
      name: user.name,
      bio: user.bio,
      role: user.role,
      is_active: user.is_active,
      date_joined: user.date_joined,
      has_avatar: user.has_avatar,
      avatar_version: user.avatar_version,
      tags: user.tags,
      email: admin || self ? user.email : null,
      notes: admin ? user.notes : null,
      attributes: admin || self ? user.attributes : null,
    });
  }

  private toMe(user: StoredUser): Me {
    return clone({
      id: user.id,
      email: user.email,
      name: user.name,
      bio: user.bio,
      role: user.role,
      date_joined: user.date_joined,
      has_avatar: user.has_avatar,
      avatar_version: user.avatar_version,
      permissions: {
        can_create_cases: ROLE_RANK[user.role] >= ROLE_RANK.creator,
        can_edit_cases: ROLE_RANK[user.role] >= ROLE_RANK.creator,
        can_delete_cases: user.role === "admin",
        is_admin: user.role === "admin",
      },
    });
  }

  private toCaseSummary(c: StoredCase): CaseSummary {
    return clone({
      id: c.id,
      title: c.title,
      project: c.project,
      assignee: c.assignee,
      created_at: c.created_at,
      updated_at: c.updated_at,
      version: c.version,
      tags: this.tagsFor(c.tagIds),
    });
  }

  private toCase(c: StoredCase, viewer: StoredUser): Case {
    const { tagIds, ...rest } = c;
    return clone({
      ...rest,
      tags: this.tagsFor(tagIds),
      permissions: {
        can_edit: ROLE_RANK[viewer.role] >= ROLE_RANK.creator,
        can_delete: viewer.role === "admin",
      },
      review: this.reviewStatus(c, viewer),
    });
  }

  // ---------------------------------------------------------------- review order
  // Same rules as `cases.review` in the API: a case starts at the first step
  // and moves forward one step at a time; only Admins move it into the last
  // step (the approval) or out of it.

  private activeSteps(categoryId: string): StoredTag[] {
    const key = (t: StoredTag) => [t.position, t.name, t.id] as const;
    return [...this.tags.values()]
      .filter((t) => t.categoryId === categoryId && t.is_active)
      .sort((a, b) => {
        const [x, y] = [key(a), key(b)];
        return x[0] - y[0] || x[1].localeCompare(y[1]) || x[2].localeCompare(y[2]);
      });
  }

  private reviewStatus(c: StoredCase, viewer: StoredUser): Case["review"] {
    const project = c.project ? this.projects.get(c.project.id) : undefined;
    if (!project) return null;
    const workflow = this.categories.get(project.workflowId)!;
    const steps = this.activeSteps(workflow.id);
    const stepId = this.stepOf(c, workflow.id);
    const final = steps.at(-1);
    const complete = stepId !== null && stepId === final?.id;
    const index = stepId === null ? -1 : steps.findIndex((s) => s.id === stepId);
    const next = complete ? undefined : steps[index + 1];
    const needsAdmin = next !== undefined && (next.id === final?.id || next.requires_admin);
    const mayMove = ROLE_RANK[viewer.role] >= ROLE_RANK.creator;
    return {
      workflow: { id: workflow.id, name: workflow.name },
      step: stepId ? (this.tagsFor([stepId])[0] ?? null) : null,
      next_step: next ? (this.tagsFor([next.id])[0] ?? null) : null,
      complete,
      next_needs_admin: needsAdmin,
      can_advance: Boolean(next && mayMove && (!needsAdmin || viewer.role === "admin")),
    };
  }

  private checkReviewOrder(me: StoredUser, before: string[], after: string[], field: string) {
    const categoryIds = new Set(
      [...before, ...after].map((t) => this.tags.get(t)?.categoryId).filter((c): c is string => !!c),
    );
    for (const categoryId of categoryIds) {
      const category = this.categories.get(categoryId);
      if (!category?.exclusive || !category.applies_to_cases) continue;
      const inCategory = (ids: string[]) => ids.find((t) => this.tags.get(t)?.categoryId === categoryId) ?? null;
      const [oldId, newId] = [inCategory(before), inCategory(after)];
      if (oldId === newId) continue;
      const steps = this.activeSteps(categoryId);
      const finalId = steps.at(-1)?.id;
      if (oldId !== null && oldId === finalId && me.role !== "admin")
        throw new ApiError("forbidden", REOPEN_DENIED, { status: 403, code: "permission_denied" });
      if (newId !== null) {
        const order = (id: string) => {
          const t = this.tags.get(id)!;
          return [t.position, t.name, t.id] as const;
        };
        const cmp = (a: string, b: string) => {
          const [x, y] = [order(a), order(b)];
          return x[0] - y[0] || x[1].localeCompare(y[1]) || x[2].localeCompare(y[2]);
        };
        const skipped = steps.filter((s) => (oldId === null || cmp(s.id, oldId) > 0) && cmp(s.id, newId) < 0);
        if (skipped.length) {
          const names = skipped.map((s) => `"${s.name}"`).join(", ");
          const message = `A case moves one step at a time; it must pass through ${names} before "${this.tags.get(newId)!.name}".`;
          throw new ApiError("validation", message, { status: 400, code: "review_order", fieldErrors: { [field]: [message] } });
        }
      }
      if (newId !== null && me.role !== "admin") {
        if (newId === finalId) throw new ApiError("forbidden", APPROVE_DENIED, { status: 403, code: "permission_denied" });
        const target = this.tags.get(newId)!;
        if (target.requires_admin)
          throw new ApiError("forbidden", `Only an Admin can move a case to "${target.name}".`, { status: 403, code: "permission_denied" });
      }
    }
  }

  private toProject(p: StoredProject, detail = true): Project {
    const { tagIds, members, workflowId, ...rest } = p;
    const workflow = this.categories.get(workflowId)!;
    return clone({
      ...rest,
      workflow: { id: workflow.id, name: workflow.name },
      members: detail ? members : null,
      tags: this.tagsFor(tagIds),
    });
  }

  /** Same rules as `projects.workflows.resolve_workflow` in the API. */
  private resolveWorkflow(id: string | null | undefined, errors: FieldErrors): string {
    if (!id) {
      errors.workflow = ["Choose a review workflow."];
      return "";
    }
    const category = this.categories.get(id);
    if (!category) errors.workflow = ["No such review workflow."];
    else if (!category.exclusive || !category.applies_to_cases)
      errors.workflow = ["Only a category whose tags are exclusive and used on cases can be a review workflow."];
    else if (!isReviewWorkflow(this.toCategory(category))) errors.workflow = ["This workflow has no active steps yet; add one first."];
    return id;
  }

  private workflowInUse(categoryId: string): boolean {
    return [...this.projects.values()].some((p) => p.workflowId === categoryId);
  }

  /** The case's tag from its project's workflow, if any. */
  private casesOn(tagId: string | undefined): number {
    if (!tagId) return 0;
    return [...this.cases.values()].filter((c) => c.tagIds.includes(tagId)).length;
  }

  private finalStepId(categoryId: string | null): string | undefined {
    return categoryId ? this.activeSteps(categoryId).at(-1)?.id : undefined;
  }

  /** Like the API's protect_completion: a step edit may not change which
   * step is last while cases sit on the old last step (they would be
   * reopened) or the new one (they would be completed without approval). */
  private protectCompletion(categoryId: string | null, beforeFinal: string | undefined) {
    const category = categoryId ? this.categories.get(categoryId) : undefined;
    if (!category?.exclusive || !category.applies_to_cases) return;
    const afterFinal = this.finalStepId(categoryId);
    if (afterFinal === beforeFinal) return;
    const cases = (n: number) => (n === 1 ? "1 case" : `${n} cases`);
    const reopened = this.casesOn(beforeFinal);
    if (reopened)
      throw conflict(
        "completed_cases",
        `${cases(reopened)} completed at "${this.tags.get(beforeFinal!)!.name}", the last step. This change would make another step the last one and reopen them without a record. Reopen or move those cases first.`,
      );
    const completed = this.casesOn(afterFinal);
    if (completed)
      throw conflict(
        "completed_cases",
        `${cases(completed)} at "${this.tags.get(afterFinal!)!.name}" would become complete without an Admin's approval, because this change makes it the last step. Move those cases first.`,
      );
  }

  private stepOf(c: StoredCase, workflowId: string): string | null {
    return c.tagIds.find((t) => this.tags.get(t)?.categoryId === workflowId) ?? null;
  }

  private toCategory(category: StoredCategory): TagCategory {
    const tags = [...this.tags.values()]
      .filter((t) => t.categoryId === category.id)
      .sort((a, b) => a.position - b.position)
      .map((t) => this.toTag(t));
    return clone({ ...category, tags });
  }

  private cleanText(value: unknown, field: string, errors: FieldErrors, options: { required?: boolean; max: number }) {
    const text = typeof value === "string" ? value.replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F]/g, "").trim() : "";
    if (options.required && !text) errors[field] = ["This field is required."];
    else if (text.length > options.max) errors[field] = [`Use at most ${options.max} characters.`];
    return text;
  }

  private resolveProject(id: string | null | undefined, errors: FieldErrors) {
    if (!id) return null;
    const project = this.projects.get(id);
    if (!project) {
      errors.project = ["Choose an existing project."];
      return null;
    }
    return { id: project.id, name: project.name };
  }

  private resolveAssignee(id: string | null | undefined, errors: FieldErrors) {
    if (!id) return null;
    const user = this.users.get(id);
    if (!user || !user.is_active) {
      errors.assignee = ["Choose an active user."];
      return null;
    }
    return this.ref(user);
  }

  private validateTags(ids: string[], entity: EntityType, actor: StoredUser, errors: FieldErrors) {
    const seenExclusive = new Map<string, string>();
    for (const id of ids) {
      const tag = this.tags.get(id);
      if (!tag || !tag.is_active) {
        errors.tags = ["One of the tags no longer exists."];
        return;
      }
      const category = tag.categoryId ? this.categories.get(tag.categoryId) : undefined;
      if (category) {
        if (!categoryAppliesTo(this.toCategory(category), entity)) {
          errors.tags = [`"${category.name}" tags can't be used here.`];
          return;
        }
        if (category.restricted && actor.role !== "admin") {
          errors.tags = [`Only Admins can apply "${category.name}" tags.`];
          return;
        }
        if (category.exclusive) {
          if (seenExclusive.has(category.id)) {
            errors.tags = [`Choose only one "${category.name}" step.`];
            return;
          }
          seenExclusive.set(category.id, id);
        }
      }
    }
  }

  private validateAttributes(entity: EntityType, values: Attributes, errors: FieldErrors, creating: boolean) {
    const defs = [...this.attributes.values()].filter((d) => d.entity_type === entity && d.is_active);
    const out: Attributes = {};
    for (const [key, value] of Object.entries(values)) {
      const def = defs.find((d) => d.key === key);
      if (!def) {
        errors[`attributes.${key}`] = ["Unknown field."];
        continue;
      }
      const empty = value === null || value === "";
      if (empty) {
        if (def.is_required) errors[`attributes.${key}`] = ["This field is required."];
        out[key] = null;
        continue;
      }
      const t = def.data_type;
      const numeric = typeof value === "number" ? value : typeof value === "string" ? Number(value) : NaN;
      const ok =
        (t === "number" && value !== "" && typeof value !== "boolean" && Number.isFinite(numeric)) ||
        (t === "boolean" && typeof value === "boolean") ||
        (t === "choice" && typeof value === "string" && def.choices.includes(value)) ||
        (t === "date" && typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value)) ||
        (t === "datetime" && typeof value === "string" && !Number.isNaN(Date.parse(value))) ||
        ((t === "text" || t === "long_text") && typeof value === "string");
      if (!ok) errors[`attributes.${key}`] = [`Enter a valid ${def.label.toLowerCase()}.`];
      // Like the API, numbers come back as exact decimal strings.
      else out[key] = t === "number" ? String(numeric) : value;
    }
    if (creating) {
      for (const def of defs) {
        if (def.is_required && (out[def.key] === undefined || out[def.key] === null)) {
          errors[`attributes.${def.key}`] = ["This field is required."];
        }
      }
    }
    return out;
  }

  private diff<T extends object>(before: T, after: T, keys: (keyof T)[]): AuditEvent["changes"] {
    const changes: AuditEvent["changes"] = {};
    for (const key of keys) {
      if (JSON.stringify(before[key]) !== JSON.stringify(after[key])) {
        changes[String(key)] = { from: clone(before[key]), to: clone(after[key]) };
      }
    }
    return changes;
  }

  private activeAdmins(): StoredUser[] {
    return [...this.users.values()].filter((u) => u.role === "admin" && u.is_active);
  }

  // ---------------------------------------------------------------- session

  async me(): Promise<Me> {
    await this.delay();
    return this.toMe(this.actor());
  }

  async login(input: LoginInput): Promise<Me> {
    await this.delay();
    const email = input.email.trim().toLowerCase();
    const user = [...this.users.values()].find((u) => u.email.toLowerCase() === email);
    if (!user || user.password !== input.password || !user.is_active) {
      throw new ApiError("validation", "Email or password is incorrect.", { status: 400, code: "invalid_credentials" });
    }
    this.sessionUserId = user.id;
    return this.toMe(user);
  }

  async signup(input: SignupInput): Promise<Me> {
    await this.delay();
    const errors: FieldErrors = {};
    const email = input.email.trim();
    const name = this.cleanText(input.name, "name", errors, { required: true, max: 150 });
    if (!EMAIL_RE.test(email) || email.length > 254) errors.email = ["Enter a valid email address."];
    if (input.password.length < 12) errors.password = ["Use at least 12 characters."];
    if (Object.keys(errors).length) throw validation(errors);
    if ([...this.users.values()].some((u) => u.email.toLowerCase() === email.toLowerCase())) {
      throw new ApiError("conflict", "An account with this email already exists.", {
        status: 409,
        code: "email_taken",
        fieldErrors: { email: ["An account with this email already exists."] },
      });
    }
    const first = this.users.size === 0;
    const user = this.insertUser({ email, name, password: input.password });
    this.sessionUserId = user.id;
    this.record("user", user.id, "created", 1);
    // like the API: the first Admin finds a starter review workflow ready
    if (first && !this.hasWorkflow()) this.insertWorkflow("Review");
    return this.toMe(user);
  }

  private hasWorkflow(): boolean {
    return [...this.categories.values()].some((c) => c.exclusive && c.applies_to_cases && this.activeSteps(c.id).length > 0);
  }

  /** Creates a user directly (seeding and tests). First user is Admin. */
  insertUser(input: { email: string; name: string; password: string; role?: Role; bio?: string }): StoredUser {
    const at = this.timestamp();
    const role: Role = this.users.size === 0 ? "admin" : (input.role ?? "reader");
    const user: StoredUser = {
      id: newPublicId("U"),
      email: input.email,
      name: input.name,
      role,
      is_active: true,
      has_avatar: false,
      avatar_version: null,
      date_joined: at,
      version: 1,
      bio: input.bio ?? "",
      notes: "",
      tags: [],
      attributes: {},
      password: input.password,
      avatar: null,
    };
    this.users.set(user.id, user);
    return user;
  }

  /** Signs a user in without a password (tests). */
  /**
   * Test and demo helper: a review workflow with ordered steps, created
   * without a signed-in Admin (like `insertUser`). Returns the existing one
   * if a category with this name exists.
   */
  insertWorkflow(name = "Clinical workflow", steps = ["Triage", "Clinical review", "Approved"]): { id: string; stepIds: string[] } {
    const existing = [...this.categories.values()].find((c) => c.name === name);
    if (existing) {
      const stepIds = [...this.tags.values()].filter((t) => t.categoryId === existing.id).sort((a, b) => a.position - b.position).map((t) => t.id);
      return { id: existing.id, stepIds };
    }
    const id = newPublicId("G");
    this.categories.set(id, {
      id,
      name,
      description: "",
      exclusive: true,
      restricted: false,
      applies_to_cases: true,
      applies_to_users: false,
      applies_to_projects: false,
      position: this.categories.size,
    });
    const stepIds = steps.map((stepName, position) => {
      const tag: StoredTag = { id: newPublicId("T"), name: stepName, color: "#10A5E7", description: "", position, is_active: true, requires_admin: false, categoryId: id };
      this.tags.set(tag.id, tag);
      return tag.id;
    });
    return { id, stepIds };
  }

  signInAs(userId: string): void {
    if (!this.users.has(userId)) throw new Error(`No mock user ${userId}`);
    this.sessionUserId = userId;
  }

  async logout(): Promise<void> {
    await this.delay();
    this.sessionUserId = null;
  }

  // ---------------------------------------------------------------- cases

  /** Same fields the API searches: title, description and text custom fields. */
  private caseHaystack(c: StoredCase): string {
    const textKeys = new Set(
      [...this.attributes.values()]
        .filter((d) => d.entity_type === "case" && (d.data_type === "text" || d.data_type === "long_text"))
        .map((d) => d.key),
    );
    const attributeText = Object.entries(c.attributes)
      .filter(([k, v]) => textKeys.has(k) && typeof v === "string")
      .map(([, v]) => String(v));
    return [c.title, c.description, ...attributeText].join("\n").toUpperCase();
  }

  async searchCases(params: CaseSearchParams): Promise<CaseSummary[]> {
    await this.delay();
    this.actor();
    const q = (params.q ?? "").replace(/\s+/g, " ").trim().toUpperCase().slice(0, 200);
    const limit = Math.min(Math.max(params.limit ?? 20, 1), 100);
    // Like the API: an empty search with no filter returns nothing.
    if (!q && !params.project && !params.assignee && !(params.tag ?? []).length) return [];
    const rank = (c: StoredCase): number | null => {
      if (!q) return 4;
      if (c.id === q) return 0;
      if (c.id.startsWith(q)) return 1;
      if (c.title.toUpperCase().startsWith(q)) return 2;
      if (q.length >= 3 && this.caseHaystack(c).includes(q)) return 3;
      return null;
    };
    return [...this.cases.values()]
      .filter((c) => !params.project || c.project?.id === params.project)
      .filter((c) => !params.assignee || c.assignee?.id === params.assignee)
      .filter((c) => (params.tag ?? []).every((t) => c.tagIds.includes(t)))
      .map((c) => ({ c, r: rank(c) }))
      .filter((x): x is { c: StoredCase; r: number } => x.r !== null)
      .sort((a, b) => a.r - b.r || b.c.updated_at.localeCompare(a.c.updated_at))
      .slice(0, limit)
      .map(({ c }) => this.toCaseSummary(c));
  }

  async recentCases(): Promise<CaseSummary[]> {
    await this.delay();
    const me = this.actor();
    return [...this.cases.values()]
      .filter((c) => c.created_by.id === me.id || c.assignee?.id === me.id)
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .slice(0, 10)
      .map((c) => this.toCaseSummary(c));
  }

  async latestCases(limit = 25): Promise<CaseSummary[]> {
    await this.delay();
    this.actor();
    return [...this.cases.values()]
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .slice(0, Math.min(Math.max(limit, 1), 100))
      .map((c) => this.toCaseSummary(c));
  }

  async moveCase(id: string, stepId: string, expectedVersion: number): Promise<Case> {
    await this.delay();
    const me = this.require("creator");
    const step = this.tags.get(stepId);
    const current = this.cases.get(id);
    if (!step || !current) throw notFound();
    if (current.version !== expectedVersion)
      throw conflict("stale_version", "This case was changed by someone else. Reload and try again.");
    const project = current.project ? this.projects.get(current.project.id) : undefined;
    if (!project) throw validation({ step: ["Add the case to a project first."] });
    if (project.is_archived) throw validation({ step: ["This case's project is archived."] });
    if (step.categoryId !== project.workflowId) throw validation({ step: ["This step is not part of the project's review workflow."] });
    if (!step.is_active) throw validation({ step: ["This step has been retired."] });
    if (this.categories.get(project.workflowId)?.restricted && me.role !== "admin") throw forbidden();
    const old = this.stepOf(current, project.workflowId);
    if (old === stepId) return this.toCase(current, me);
    const next = clone(current);
    next.tagIds = [...next.tagIds.filter((t) => t !== old), stepId];
    this.checkReviewOrder(me, current.tagIds, next.tagIds, "step");
    next.version += 1;
    next.updated_at = this.timestamp();
    next.updated_by = this.ref(me);
    this.cases.set(id, next);
    this.recordTagChanges("case", id, current.tagIds, next.tagIds, next.version);
    return this.toCase(next, me);
  }

  async getCase(id: string): Promise<Case> {
    await this.delay();
    const me = this.actor();
    const c = this.cases.get(id);
    if (!c) throw notFound();
    return this.toCase(c, me);
  }

  async createCase(input: CaseInput): Promise<Case> {
    await this.delay();
    const me = this.require("creator");
    const errors: FieldErrors = {};
    const title = this.cleanText(input.title, "title", errors, { required: true, max: 200 });
    const description = this.cleanText(input.description, "description", errors, { max: 20000 });
    const project = this.resolveProject(input.project, errors);
    const assignee = this.resolveAssignee(input.assignee, errors);
    this.validateTags(input.tags, "case", me, errors);
    const attributes = this.validateAttributes("case", input.attributes, errors, true);
    if (Object.keys(errors).length) throw validation(errors);
    this.checkReviewOrder(me, [], [...new Set(input.tags)], "tags");
    const at = this.timestamp();
    const c: StoredCase = {
      id: newPublicId("C"),
      title,
      description,
      project,
      assignee,
      created_by: this.ref(me),
      updated_by: this.ref(me),
      created_at: at,
      updated_at: at,
      version: 1,
      attributes,
      tagIds: [...new Set(input.tags)],
    };
    this.cases.set(c.id, c);
    this.record("case", c.id, "created", 1, { title: { from: null, to: title } });
    this.recordTagChanges("case", c.id, [], c.tagIds, 1);
    return this.toCase(c, me);
  }

  async updateCase(id: string, patch: CasePatch): Promise<Case> {
    await this.delay();
    const me = this.require("creator");
    const current = this.cases.get(id);
    if (!current) throw notFound();
    if (patch.expected_version !== current.version) {
      throw conflict("stale_version", "Someone else changed this case. Reload to see their changes.");
    }
    const errors: FieldErrors = {};
    const next: StoredCase = clone(current);
    if (patch.title !== undefined) next.title = this.cleanText(patch.title, "title", errors, { required: true, max: 200 });
    if (patch.description !== undefined)
      next.description = this.cleanText(patch.description, "description", errors, { max: 20000 });
    if (patch.project !== undefined) next.project = this.resolveProject(patch.project, errors);
    if (patch.assignee !== undefined) next.assignee = this.resolveAssignee(patch.assignee, errors);
    if (patch.tags !== undefined) {
      this.validateTags(patch.tags, "case", me, errors);
      next.tagIds = [...new Set(patch.tags)];
    }
    if (patch.attributes !== undefined) {
      next.attributes = { ...next.attributes, ...this.validateAttributes("case", patch.attributes, errors, false) };
    }
    if (Object.keys(errors).length) throw validation(errors);
    this.checkReviewOrder(me, current.tagIds, next.tagIds, "tags");
    const changes = this.diff(current, next, ["title", "description", "project", "assignee", "tagIds", "attributes"]);
    if (Object.keys(changes).length === 0) return this.toCase(current, me);
    next.version = current.version + 1;
    next.updated_at = this.timestamp();
    next.updated_by = this.ref(me);
    this.cases.set(id, next);
    // Like the API: field changes are one "updated" event, tag changes are
    // separate "untagged"/"tagged" events carrying {name, tag}.
    delete changes.tagIds;
    if (Object.keys(changes).length) this.record("case", id, "updated", next.version, changes);
    this.recordTagChanges("case", id, current.tagIds, next.tagIds, next.version);
    return this.toCase(next, me);
  }

  async deleteCase(id: string, expectedVersion?: number): Promise<void> {
    await this.delay();
    const me = this.require("admin");
    const c = this.cases.get(id);
    if (!c) throw notFound();
    if (expectedVersion !== undefined && expectedVersion !== c.version)
      throw conflict("stale_version", "Someone else changed this case. Reload before deleting it.");
    this.cases.delete(id);
    this.deletionLog.push({ caseId: id, deletedBy: me.id, at: this.timestamp() });
    this.record("case", id, "deleted", c.version);
  }

  async history(entity: EntityType, id: string): Promise<AuditEvent[]> {
    await this.delay();
    this.actor();
    const events = this.audit.filter((e) => e.entity === entity && e.entityId === id);
    const exists = entity === "case" ? this.cases.has(id) : entity === "user" ? this.users.has(id) : this.projects.has(id);
    if (!events.length && !exists) throw notFound();
    return events.map(({ entity: _e, entityId: _id, ...event }) => clone(event)).reverse();
  }

  // ---------------------------------------------------------------- users

  async searchUsers(params: UserSearchParams): Promise<User[]> {
    await this.delay();
    this.actor();
    const q = (params.q ?? "").trim().toLowerCase().slice(0, 200);
    return [...this.users.values()]
      .filter((u) => !params.role || u.role === params.role)
      .filter(
        (u) =>
          !q ||
          u.id.toLowerCase() === q ||
          u.email.toLowerCase() === q ||
          (q.length >= 1 && u.name.toLowerCase().includes(q)),
      )
      .sort((a, b) => b.date_joined.localeCompare(a.date_joined))
      .slice(0, Math.min(Math.max(params.limit ?? 50, 1), 100))
      .map((u) => this.toUser(u));
  }

  async recentUsers(): Promise<User[]> {
    await this.delay();
    this.actor();
    return [...this.users.values()]
      .sort((a, b) => b.date_joined.localeCompare(a.date_joined))
      .slice(0, 20)
      .map((u) => this.toUser(u));
  }

  async getUser(id: string): Promise<User> {
    await this.delay();
    this.actor();
    const user = this.users.get(id);
    if (!user) throw notFound();
    return this.toUser(user);
  }

  async updateUser(id: string, patch: UserPatch): Promise<User> {
    await this.delay();
    const me = this.actor();
    const user = this.users.get(id);
    if (!user) throw notFound();
    const isAdmin = me.role === "admin";
    const selfFields = ["name", "bio"];
    const touched = Object.keys(patch).filter((k) => patch[k as keyof UserPatch] !== undefined);
    if (!isAdmin && (me.id !== id || touched.some((k) => !selfFields.includes(k)))) throw forbidden();
    const errors: FieldErrors = {};
    const next: StoredUser = clone(user);
    if (patch.name !== undefined) next.name = this.cleanText(patch.name, "name", errors, { required: true, max: 150 });
    if (patch.bio !== undefined) next.bio = this.cleanText(patch.bio, "bio", errors, { max: 2000 });
    if (patch.notes !== undefined) next.notes = this.cleanText(patch.notes, "notes", errors, { max: 5000 });
    if (patch.email !== undefined) {
      const email = patch.email.trim();
      if (!EMAIL_RE.test(email)) errors.email = ["Enter a valid email address."];
      else if ([...this.users.values()].some((u) => u.id !== id && u.email.toLowerCase() === email.toLowerCase()))
        errors.email = ["An account with this email already exists."];
      next.email = email;
    }
    if (patch.is_active !== undefined) {
      if (!patch.is_active && me.id === id) throw conflict("self_deactivate", "You can't deactivate your own account.");
      if (!patch.is_active && user.role === "admin" && this.activeAdmins().length <= 1)
        throw conflict("last_admin", "Athena needs at least one active Admin.");
      next.is_active = patch.is_active;
    }
    if (patch.tags !== undefined) {
      this.validateTags(patch.tags, "user", me, errors);
      next.tags = this.tagsFor([...new Set(patch.tags)]);
    }
    if (patch.attributes !== undefined)
      next.attributes = { ...next.attributes, ...this.validateAttributes("user", patch.attributes, errors, false) };
    if (Object.keys(errors).length) throw validation(errors);
    const changes = this.diff(user, next, ["name", "email", "bio", "notes", "is_active", "tags", "attributes"]);
    if (Object.keys(changes).length) {
      next.version = user.version + 1;
      this.users.set(id, next);
      this.syncUserName(next);
      this.record("user", id, "updated", next.version, changes);
    }
    return this.toUser(this.users.get(id)!);
  }

  /** Keeps denormalised name copies in cases and projects current. */
  private syncUserName(user: StoredUser) {
    for (const c of this.cases.values()) {
      if (c.assignee?.id === user.id) c.assignee = this.ref(user);
      if (c.created_by.id === user.id) c.created_by = this.ref(user);
      if (c.updated_by.id === user.id) c.updated_by = this.ref(user);
    }
    for (const p of this.projects.values()) {
      p.members = p.members.map((m) => (m.id === user.id ? this.ref(user) : m));
    }
  }

  async setRole(id: string, role: Role): Promise<User> {
    await this.delay();
    this.require("admin");
    const user = this.users.get(id);
    if (!user) throw notFound();
    if (!(role in ROLE_RANK)) throw validation({ role: ["Choose Reader, Creator or Admin."] });
    if (user.role === "admin" && role !== "admin" && this.activeAdmins().length <= 1) {
      throw conflict("last_admin", "Athena needs at least one active Admin.");
    }
    if (user.role !== role) {
      const from = user.role;
      user.role = role;
      user.version += 1;
      this.record("user", id, "role_changed", user.version, { role: { from, to: role } });
    }
    return this.toUser(user);
  }

  async userCases(id: string): Promise<CaseSummary[]> {
    await this.delay();
    this.actor();
    if (!this.users.has(id)) throw notFound();
    return [...this.cases.values()]
      .filter((c) => c.assignee?.id === id)
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .map((c) => this.toCaseSummary(c));
  }

  avatarUrl(id: string, version: number | null): string | null {
    if (version === null) return null;
    return this.users.get(id)?.avatar ?? null;
  }

  async uploadAvatar(id: string, file: Blob): Promise<User> {
    await this.delay();
    const me = this.actor();
    if (me.id !== id && me.role !== "admin") throw forbidden();
    const user = this.users.get(id);
    if (!user) throw notFound();
    if (!file.type.startsWith("image/")) throw validation({ image: ["Upload a PNG, JPEG or WebP image."] });
    if (file.size > 5 * 1024 * 1024) throw validation({ image: ["Use an image under 5 MB."] });
    user.avatar = await blobToDataUrl(file);
    user.has_avatar = true;
    user.avatar_version = (user.avatar_version ?? 0) + 1;
    return this.toUser(user);
  }

  async removeAvatar(id: string): Promise<void> {
    await this.delay();
    const me = this.actor();
    if (me.id !== id && me.role !== "admin") throw forbidden();
    const user = this.users.get(id);
    if (!user) throw notFound();
    user.avatar = null;
    user.has_avatar = false;
    user.avatar_version = null;
  }

  // ---------------------------------------------------------------- projects

  async searchProjects(params: { q?: string; mine?: boolean } = {}): Promise<Project[]> {
    await this.delay();
    const me = this.actor();
    const needle = (params.q ?? "").trim().toLowerCase();
    return [...this.projects.values()]
      .filter((p) => !needle || p.id.toLowerCase() === needle || p.name.toLowerCase().includes(needle))
      .filter((p) => !params.mine || p.members.some((m) => m.id === me.id))
      .sort((a, b) => a.name.localeCompare(b.name))
      .map((p) => this.toProject(p, false));
  }

  async getProject(id: string): Promise<Project> {
    await this.delay();
    this.actor();
    const p = this.projects.get(id);
    if (!p) throw notFound();
    return this.toProject(p);
  }

  async createProject(input: ProjectInput): Promise<Project> {
    await this.delay();
    const me = this.require("admin");
    const errors: FieldErrors = {};
    const name = this.cleanText(input.name, "name", errors, { required: true, max: 150 });
    const description = this.cleanText(input.description, "description", errors, { max: 5000 });
    const workflowId = this.resolveWorkflow(input.workflow, errors);
    if (name && [...this.projects.values()].some((p) => p.name.toLowerCase() === name.toLowerCase()))
      errors.name = ["A project with this name already exists."];
    this.validateTags(input.tags, "project", me, errors);
    const attributes = this.validateAttributes("project", input.attributes, errors, true);
    if (Object.keys(errors).length) throw validation(errors);
    const at = this.timestamp();
    const p: StoredProject = {
      id: newPublicId("P"),
      name,
      description,
      is_archived: false,
      created_at: at,
      updated_at: at,
      version: 1,
      members: [],
      attributes,
      tagIds: [...new Set(input.tags)],
      workflowId,
    };
    this.projects.set(p.id, p);
    this.record("project", p.id, "created", 1);
    return this.toProject(p);
  }

  async updateProject(id: string, patch: ProjectPatch): Promise<Project> {
    await this.delay();
    const me = this.require("admin");
    const current = this.projects.get(id);
    if (!current) throw notFound();
    if (patch.expected_version !== current.version)
      throw conflict("stale_version", "Someone else changed this project. Reload to see their changes.");
    const errors: FieldErrors = {};
    const next = clone(current);
    if (patch.name !== undefined) {
      next.name = this.cleanText(patch.name, "name", errors, { required: true, max: 150 });
      if ([...this.projects.values()].some((p) => p.id !== id && p.name.toLowerCase() === next.name.toLowerCase()))
        errors.name = ["A project with this name already exists."];
    }
    if (patch.description !== undefined)
      next.description = this.cleanText(patch.description, "description", errors, { max: 5000 });
    if (patch.workflow !== undefined) next.workflowId = this.resolveWorkflow(patch.workflow, errors);
    if (patch.tags !== undefined) {
      this.validateTags(patch.tags, "project", me, errors);
      next.tagIds = [...new Set(patch.tags)];
    }
    if (patch.attributes !== undefined)
      next.attributes = { ...next.attributes, ...this.validateAttributes("project", patch.attributes, errors, false) };
    if (Object.keys(errors).length) throw validation(errors);
    const changes = this.diff(current, next, ["name", "description", "workflowId", "tagIds", "attributes"]);
    if (changes.workflowId) {
      changes.workflow = changes.workflowId;
      delete changes.workflowId;
    }
    if (!Object.keys(changes).length) return this.toProject(current);
    next.version += 1;
    next.updated_at = this.timestamp();
    this.projects.set(id, next);
    for (const c of this.cases.values()) if (c.project?.id === id) c.project = { id, name: next.name };
    this.record("project", id, "updated", next.version, changes);
    return this.toProject(next);
  }

  async deleteProject(id: string): Promise<void> {
    await this.delay();
    this.require("admin");
    if (!this.projects.has(id)) throw notFound();
    if ([...this.cases.values()].some((c) => c.project?.id === id))
      throw conflict("has_cases", "Move or delete this project's cases first.");
    this.projects.delete(id);
    this.record("project", id, "deleted", null);
  }

  async getBoard(projectId: string): Promise<Board> {
    await this.delay();
    this.actor();
    const project = this.projects.get(projectId);
    if (!project) throw notFound();
    const workflow = this.categories.get(project.workflowId)!;
    const cases = [...this.cases.values()]
      .filter((c) => c.project?.id === projectId)
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    const byStep = new Map<string | null, StoredCase[]>();
    for (const c of cases) {
      const step = this.stepOf(c, workflow.id);
      byStep.set(step, [...(byStep.get(step) ?? []), c]);
    }
    const steps = [...this.tags.values()]
      .filter((t) => t.categoryId === workflow.id && (t.is_active || byStep.has(t.id)))
      .sort((a, b) => a.position - b.position || a.name.localeCompare(b.name));
    const columns = [...(byStep.has(null) ? [null] : []), ...steps].map((step) => {
      const inColumn = byStep.get(step ? step.id : null) ?? [];
      return {
        step: step ? this.toTag(step) : null,
        total: inColumn.length,
        cases: inColumn.slice(0, 50).map((c) => this.toCaseSummary(c)),
      };
    });
    return clone({ project: { id: project.id, name: project.name }, workflow: { id: workflow.id, name: workflow.name }, columns });
  }

  async addMember(projectId: string, userId: string): Promise<Project> {
    await this.delay();
    this.require("admin");
    const p = this.projects.get(projectId);
    const user = this.users.get(userId);
    if (!p || !user) throw notFound();
    if (!p.members.some((m) => m.id === userId)) {
      p.members.push(this.ref(user));
      p.version += 1;
      this.record("project", projectId, "member_added", p.version, { members: { from: null, to: user.name } });
    }
    return this.toProject(p);
  }

  async removeMember(projectId: string, userId: string): Promise<Project> {
    await this.delay();
    this.require("admin");
    const p = this.projects.get(projectId);
    if (!p) throw notFound();
    const before = p.members.length;
    p.members = p.members.filter((m) => m.id !== userId);
    if (p.members.length !== before) {
      p.version += 1;
      this.record("project", projectId, "member_removed", p.version);
    }
    return this.toProject(p);
  }

  // ---------------------------------------------------------------- tags

  async searchTags(params: { q?: string; applies_to?: EntityType } = {}): Promise<Tag[]> {
    await this.delay();
    this.actor();
    const q = (params.q ?? "").trim().toLowerCase();
    return [...this.tags.values()]
      .filter((t) => t.is_active)
      .filter((t) => !q || t.name.toLowerCase().includes(q))
      .filter((t) => {
        if (!params.applies_to || !t.categoryId) return true;
        const category = this.categories.get(t.categoryId);
        return category ? categoryAppliesTo(this.toCategory(category), params.applies_to) : false;
      })
      .sort((a, b) => a.name.localeCompare(b.name))
      .map((t) => this.toTag(t));
  }

  async createTag(input: TagInput): Promise<Tag> {
    await this.delay();
    const me = this.require("creator");
    // like the API: only Admins add tags to a category (steps shape a workflow)
    if (input.category && me.role !== "admin") throw forbidden();
    const errors: FieldErrors = {};
    const name = this.cleanText(input.name, "name", errors, { required: true, max: 60 });
    const color = input.color ?? "#7FD3F5";
    if (!/^#[0-9a-fA-F]{6}$/.test(color)) errors.color = ["Choose a colour."];
    if (input.category && !this.categories.has(input.category)) errors.category = ["Choose an existing category."];
    const categoryId = input.category ?? null;
    if (name && [...this.tags.values()].some((t) => t.categoryId === categoryId && t.name.toLowerCase() === name.toLowerCase()))
      errors.name = ["A tag with this name already exists here."];
    if (Object.keys(errors).length) throw validation(errors);
    const tag: StoredTag = {
      id: newPublicId("T"),
      name,
      color: color.toUpperCase(),
      description: input.description ?? "",
      // like the API: after the category's last tag
      position: input.position ?? (categoryId ? Math.max(-1, ...[...this.tags.values()].filter((t) => t.categoryId === categoryId).map((t) => t.position)) + 1 : 0),
      is_active: true,
      requires_admin: input.requires_admin ?? false,
      categoryId,
    };
    if (tag.requires_admin && me.role !== "admin") throw forbidden();
    const beforeFinal = this.finalStepId(categoryId);
    this.tags.set(tag.id, tag);
    try {
      this.protectCompletion(categoryId, beforeFinal);
    } catch (error) {
      this.tags.delete(tag.id);
      throw error;
    }
    return this.toTag(tag);
  }

  async updateTag(id: string, patch: TagPatch): Promise<Tag> {
    await this.delay();
    this.require("admin");
    const tag = this.tags.get(id);
    if (!tag) throw notFound();
    const saved = { ...tag };
    const beforeFinal = this.finalStepId(tag.categoryId);
    const errors: FieldErrors = {};
    if (patch.name !== undefined) tag.name = this.cleanText(patch.name, "name", errors, { required: true, max: 60 }) || tag.name;
    if (patch.color !== undefined && patch.color !== null) {
      if (!/^#[0-9a-fA-F]{6}$/.test(patch.color)) errors.color = ["Choose a colour."];
      else tag.color = patch.color.toUpperCase();
    }
    if (patch.description !== undefined) tag.description = patch.description;
    if (patch.position !== undefined) tag.position = patch.position;
    if (patch.is_active === false && tag.categoryId && this.workflowInUse(tag.categoryId)) {
      const others = [...this.tags.values()].some((t) => t.categoryId === tag.categoryId && t.id !== tag.id && t.is_active);
      if (!others)
        throw conflict("last_step", "This is the last active step of a review workflow that projects use; add another step before retiring it.");
    }
    if (patch.is_active !== undefined) tag.is_active = patch.is_active;
    if (patch.requires_admin !== undefined) tag.requires_admin = patch.requires_admin;
    if (Object.keys(errors).length) throw validation(errors);
    try {
      this.protectCompletion(tag.categoryId, beforeFinal);
    } catch (error) {
      Object.assign(tag, saved);
      throw error;
    }
    return this.toTag(tag);
  }

  async listCategories(): Promise<TagCategory[]> {
    await this.delay();
    this.actor();
    return [...this.categories.values()]
      .sort((a, b) => a.position - b.position || a.name.localeCompare(b.name))
      .map((c) => this.toCategory(c));
  }

  async createCategory(input: TagCategoryInput): Promise<TagCategory> {
    await this.delay();
    this.require("admin");
    const errors: FieldErrors = {};
    const name = this.cleanText(input.name, "name", errors, { required: true, max: 60 });
    if (!input.applies_to_cases && !input.applies_to_users && !input.applies_to_projects)
      errors.applies_to = ["Choose at least one record type."];
    if (name && [...this.categories.values()].some((c) => c.name.toLowerCase() === name.toLowerCase()))
      errors.name = ["A category with this name already exists."];
    if (Object.keys(errors).length) throw validation(errors);
    const category: StoredCategory = {
      id: newPublicId("G"),
      name,
      description: input.description ?? "",
      exclusive: input.exclusive,
      restricted: input.restricted,
      applies_to_cases: input.applies_to_cases,
      applies_to_users: input.applies_to_users,
      applies_to_projects: input.applies_to_projects,
      position: input.position ?? this.categories.size,
    };
    this.categories.set(category.id, category);
    return this.toCategory(category);
  }

  async updateCategory(id: string, patch: TagCategoryPatch): Promise<TagCategory> {
    await this.delay();
    this.require("admin");
    const category = this.categories.get(id);
    if (!category) throw notFound();
    const errors: FieldErrors = {};
    if (patch.name !== undefined) {
      const name = this.cleanText(patch.name, "name", errors, { required: true, max: 60 });
      if (name) category.name = name;
    }
    const applies = {
      applies_to_cases: patch.applies_to_cases ?? category.applies_to_cases,
      applies_to_users: patch.applies_to_users ?? category.applies_to_users,
      applies_to_projects: patch.applies_to_projects ?? category.applies_to_projects,
    };
    if (!applies.applies_to_cases && !applies.applies_to_users && !applies.applies_to_projects)
      errors.applies_to = ["Choose at least one record type."];
    const staysWorkflow = (patch.exclusive ?? category.exclusive) && applies.applies_to_cases;
    if (!staysWorkflow && this.workflowInUse(id))
      throw conflict(
        "workflow_in_use",
        "Projects use this category as their review workflow, so it must stay exclusive and used on cases. Move those projects to another workflow first.",
      );
    if (patch.exclusive === true && !category.exclusive) {
      const tagIds = new Set([...this.tags.values()].filter((t) => t.categoryId === id).map((t) => t.id));
      const holdsTwo = [...this.cases.values()].some((c) => c.tagIds.filter((t) => tagIds.has(t)).length > 1);
      if (holdsTwo) throw conflict("exclusive_violation", "Some cases hold more than one of these tags.");
    }
    if (Object.keys(errors).length) throw validation(errors);
    if (patch.exclusive !== undefined) category.exclusive = patch.exclusive;
    if (patch.restricted !== undefined) category.restricted = patch.restricted;
    if (patch.description !== undefined) category.description = patch.description;
    if (patch.position !== undefined) category.position = patch.position;
    Object.assign(category, applies);
    return this.toCategory(category);
  }

  // ---------------------------------------------------------------- custom fields

  async listAttributes(entity: EntityType): Promise<AttributeDefinition[]> {
    await this.delay();
    this.actor();
    return [...this.attributes.values()]
      .filter((d) => d.entity_type === entity)
      .sort((a, b) => a.position - b.position)
      .map(clone);
  }

  async createAttribute(input: AttributeInput): Promise<AttributeDefinition> {
    await this.delay();
    this.require("admin");
    const errors: FieldErrors = {};
    const key = input.key.trim();
    if (!/^[a-z][a-z0-9_]{0,49}$/.test(key)) errors.key = ["Use lowercase letters, numbers and underscores."];
    else if ([...this.attributes.values()].some((d) => d.entity_type === input.entity_type && d.key === key))
      errors.key = ["This key is already used."];
    const label = this.cleanText(input.label, "label", errors, { required: true, max: 100 });
    if (input.data_type === "choice" && input.choices.filter((o) => o.trim()).length === 0)
      errors.choices = ["Add at least one option."];
    if (Object.keys(errors).length) throw validation(errors);
    const def: AttributeDefinition = {
      id: newPublicId("A"),
      entity_type: input.entity_type,
      key,
      label,
      data_type: input.data_type,
      choices: input.data_type === "choice" ? input.choices.map((o) => o.trim()).filter(Boolean) : [],
      is_required: input.is_required,
      help_text: input.help_text ?? "",
      position: [...this.attributes.values()].filter((d) => d.entity_type === input.entity_type).length,
      is_active: true,
    };
    this.attributes.set(def.id, def);
    return clone(def);
  }

  async updateAttribute(id: string, patch: AttributePatch): Promise<AttributeDefinition> {
    await this.delay();
    this.require("admin");
    const def = this.attributes.get(id);
    if (!def) throw notFound();
    const errors: FieldErrors = {};
    if (patch.label !== undefined) {
      const label = this.cleanText(patch.label, "label", errors, { required: true, max: 100 });
      if (label) def.label = label;
    }
    if (patch.choices !== undefined && def.data_type === "choice") {
      const options = patch.choices.map((o) => o.trim()).filter(Boolean);
      const removed = def.choices.filter((o) => !options.includes(o));
      const inUse = [...this.cases.values()].some((c) => removed.includes(String(c.attributes[def.key])));
      if (inUse) throw conflict("choice_in_use", "An option you removed is still used by a case.");
      if (!options.length) errors.choices = ["Add at least one option."];
      else def.choices = options;
    }
    if (Object.keys(errors).length) throw validation(errors);
    if (patch.is_required !== undefined) def.is_required = patch.is_required;
    if (patch.help_text !== undefined) def.help_text = patch.help_text;
    if (patch.is_active !== undefined) def.is_active = patch.is_active;
    if (patch.position !== undefined) def.position = patch.position;
    return clone(def);
  }

  /** Records (of the field's type) holding a value for it. */
  private recordsWithValue(def: AttributeDefinition): { id: string; attributes: Attributes }[] {
    const records: { id: string; attributes: Attributes }[] =
      def.entity_type === "case" ? [...this.cases.values()] : def.entity_type === "user" ? [...this.users.values()] : [...this.projects.values()];
    return records.filter((r) => r.attributes[def.key] !== undefined && r.attributes[def.key] !== null);
  }

  async attributeUsage(id: string): Promise<number> {
    await this.delay();
    this.require("admin");
    const def = this.attributes.get(id);
    if (!def) throw notFound();
    return this.recordsWithValue(def).length;
  }

  async removeAttribute(id: string, confirmRecords?: number): Promise<number> {
    await this.delay();
    this.require("admin");
    const def = this.attributes.get(id);
    if (!def) throw notFound();
    const holders = this.recordsWithValue(def);
    if (holders.length && confirmRecords !== holders.length) {
      const noun = holders.length === 1 ? def.entity_type : `${def.entity_type}s`;
      throw conflict("field_in_use", `${holders.length} ${noun} ${holders.length === 1 ? "holds" : "hold"} a value for "${def.label}". Confirm to delete the field and those values.`);
    }
    for (const record of holders) {
      const version = "version" in record && typeof record.version === "number" ? record.version : null;
      this.record(def.entity_type, record.id, "attribute_cleared", version, {
        attributes: { [def.key]: { from: record.attributes[def.key], to: null } },
        field_removed: def.label,
      });
      delete record.attributes[def.key];
    }
    this.attributes.delete(id);
    return holders.length;
  }
}

function blobToDataUrl(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result));
    reader.onerror = () => reject(validation({ image: ["We couldn't read that image."] }));
    reader.readAsDataURL(blob);
  });
}
