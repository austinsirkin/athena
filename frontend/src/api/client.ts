/**
 * The contract between the UI and the backend.
 *
 * Components depend only on this interface (through `useApi()`), never on
 * `fetch`. `HttpApi` talks to the Django API; `MockApi` is an in-memory
 * implementation with the same rules, used for tests and for developing the
 * UI without a backend. Every method either resolves with validated data or
 * rejects with an `ApiError`.
 */
import type {
  AttributeDefinition,
  Attributes,
  AuditEvent,
  Board,
  Case,
  CaseSummary,
  DataType,
  EntityType,
  Me,
  Project,
  Role,
  Tag,
  TagCategory,
  User,
} from "./schemas";

export interface SignupInput {
  email: string;
  password: string;
  name: string;
}

export interface LoginInput {
  email: string;
  password: string;
}

export interface CaseSearchParams {
  q?: string;
  tag?: string[];
  project?: string;
  assignee?: string;
  limit?: number;
}

export interface CaseInput {
  title: string;
  description: string;
  project: string | null;
  assignee: string | null;
  tags: string[];
  attributes: Attributes;
}

export type CasePatch = Partial<CaseInput> & { expected_version: number };

export interface UserSearchParams {
  q?: string;
  role?: Role;
  limit?: number;
}

export interface UserPatch {
  name?: string;
  email?: string;
  bio?: string;
  notes?: string;
  is_active?: boolean;
  tags?: string[];
  attributes?: Attributes;
}

export interface ProjectInput {
  name: string;
  description: string;
  /** Id of an existing review workflow (exclusive tag category used on cases). */
  workflow: string;
  tags: string[];
  attributes: Attributes;
}

export type ProjectPatch = Partial<ProjectInput> & { expected_version: number };

export interface TagInput {
  name: string;
  color?: string | null;
  description?: string;
  category?: string | null;
  position?: number;
  /** Review steps: only Admins move cases into it. Admins only. */
  requires_admin?: boolean;
}

export type TagPatch = Partial<Omit<TagInput, "category">> & { is_active?: boolean };

export interface TagCategoryInput {
  name: string;
  description?: string;
  exclusive: boolean;
  restricted: boolean;
  applies_to_cases: boolean;
  applies_to_users: boolean;
  applies_to_projects: boolean;
  position?: number;
}

export type TagCategoryPatch = Partial<TagCategoryInput>;

export interface AttributeInput {
  entity_type: EntityType;
  key: string;
  label: string;
  data_type: DataType;
  choices: string[];
  is_required: boolean;
  help_text?: string;
}

export type AttributePatch = Partial<Pick<AttributeInput, "label" | "choices" | "is_required" | "help_text">> & {
  is_active?: boolean;
  position?: number;
};

export interface AthenaApi {
  // Session
  me(): Promise<Me>;
  login(input: LoginInput): Promise<Me>;
  signup(input: SignupInput): Promise<Me>;
  logout(): Promise<void>;

  // Cases
  searchCases(params: CaseSearchParams, signal?: AbortSignal): Promise<CaseSummary[]>;
  recentCases(): Promise<CaseSummary[]>;
  /** Everyone's most recently updated cases (the cases page before a search). */
  latestCases(limit?: number): Promise<CaseSummary[]>;
  getCase(id: string): Promise<Case>;
  createCase(input: CaseInput): Promise<Case>;
  updateCase(id: string, patch: CasePatch): Promise<Case>;
  deleteCase(id: string, expectedVersion?: number): Promise<void>;
  /** Put a case at a step of its project's workflow (board drag and drop). */
  moveCase(id: string, stepId: string, expectedVersion: number): Promise<Case>;
  history(entity: EntityType, id: string): Promise<AuditEvent[]>;

  // Users
  searchUsers(params: UserSearchParams, signal?: AbortSignal): Promise<User[]>;
  recentUsers(): Promise<User[]>;
  getUser(id: string): Promise<User>;
  updateUser(id: string, patch: UserPatch): Promise<User>;
  setRole(id: string, role: Role): Promise<User>;
  userCases(id: string): Promise<CaseSummary[]>;
  avatarUrl(id: string, version: number | null): string | null;
  uploadAvatar(id: string, file: Blob): Promise<User>;
  removeAvatar(id: string): Promise<void>;

  // Projects
  searchProjects(params?: { q?: string; mine?: boolean }): Promise<Project[]>;
  getProject(id: string): Promise<Project>;
  createProject(input: ProjectInput): Promise<Project>;
  updateProject(id: string, patch: ProjectPatch): Promise<Project>;
  deleteProject(id: string): Promise<void>;
  getBoard(projectId: string): Promise<Board>;
  addMember(projectId: string, userId: string): Promise<Project>;
  removeMember(projectId: string, userId: string): Promise<Project>;

  // Tags and review steps
  searchTags(params?: { q?: string; applies_to?: EntityType }): Promise<Tag[]>;
  createTag(input: TagInput): Promise<Tag>;
  updateTag(id: string, patch: TagPatch): Promise<Tag>;
  listCategories(): Promise<TagCategory[]>;
  createCategory(input: TagCategoryInput): Promise<TagCategory>;
  updateCategory(id: string, patch: TagCategoryPatch): Promise<TagCategory>;

  // Custom fields
  listAttributes(entity: EntityType): Promise<AttributeDefinition[]>;
  createAttribute(input: AttributeInput): Promise<AttributeDefinition>;
  updateAttribute(id: string, patch: AttributePatch): Promise<AttributeDefinition>;
  /** How many records hold a value for the field. */
  attributeUsage(id: string): Promise<number>;
  /**
   * Delete a field. If records hold values, `confirmRecords` must equal their
   * number (as shown to the Admin), or it rejects with code `field_in_use`.
   * Resolves with how many values were deleted.
   */
  removeAttribute(id: string, confirmRecords?: number): Promise<number>;
}
