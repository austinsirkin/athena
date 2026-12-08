/**
 * `AthenaApi` over HTTP: Django session cookie + CSRF, JSON bodies, and
 * runtime validation of every response.
 */
import type { z } from "zod";

import type { AthenaApi, CaseSearchParams } from "./client";
import { ApiError, fallbackMessage, kindForStatus, type FieldErrors } from "./errors";
import {
  attributeDefinitionSchema,
  attributeRemovedSchema,
  attributeUsageSchema,
  auditEventSchema,
  boardSchema,
  caseSchema,
  caseSummarySchema,
  changedSchema,
  errorBodySchema,
  listOf,
  meSchema,
  projectSchema,
  tagCategorySchema,
  tagSchema,
  userSchema,
  type EntityType,
} from "./schemas";

const HISTORY_PATH: Record<EntityType, string> = { case: "cases", user: "users", project: "projects" };

const BASE = "/api/v1";
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

type Query = Record<string, string | number | boolean | string[] | undefined | null>;

interface RequestOptions {
  method?: string;
  query?: Query;
  body?: unknown;
  signal?: AbortSignal;
}

export function buildUrl(path: string, query?: Query): string {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) value.forEach((v) => params.append(key, v));
    else params.append(key, String(value));
  }
  const search = params.toString();
  return `${BASE}/${path}${search ? `?${search}` : ""}`;
}

export function readCookie(name: string, cookieString: string): string | null {
  for (const part of cookieString.split(";")) {
    const [rawKey, ...rest] = part.trim().split("=");
    if (rawKey === name) return decodeURIComponent(rest.join("="));
  }
  return null;
}

/** Encode a public id for a URL path segment; refuses anything path-like. */
export function idSegment(id: string): string {
  if (!/^[A-Za-z0-9]+$/.test(id)) throw new ApiError("not_found", fallbackMessage("not_found"));
  return id;
}

function normaliseFieldErrors(raw: Record<string, string | string[]> | undefined): FieldErrors {
  const out: FieldErrors = {};
  for (const [key, value] of Object.entries(raw ?? {})) out[key] = Array.isArray(value) ? value : [value];
  return out;
}

async function errorFromResponse(response: Response): Promise<ApiError> {
  const kind = kindForStatus(response.status);
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // Not JSON (proxy error page, empty body): fall back to a generic message.
  }
  const parsed = errorBodySchema.safeParse(body);
  if (!parsed.success) return new ApiError(kind, fallbackMessage(kind), { status: response.status });
  return new ApiError(kind, parsed.data.message || fallbackMessage(kind), {
    status: response.status,
    code: parsed.data.code,
    fieldErrors: normaliseFieldErrors(parsed.data.field_errors),
  });
}

export interface HttpApiOptions {
  fetchImpl?: typeof fetch;
  cookies?: () => string;
}

export class HttpApi implements AthenaApi {
  private readonly fetchImpl: typeof fetch;
  private readonly cookies: () => string;

  constructor(options: HttpApiOptions = {}) {
    this.fetchImpl = options.fetchImpl ?? ((...args) => fetch(...args));
    this.cookies = options.cookies ?? (() => document.cookie);
  }

  private async csrfToken(): Promise<string | null> {
    const existing = readCookie("csrftoken", this.cookies());
    if (existing) return existing;
    await this.send("auth/csrf", { method: "GET" });
    return readCookie("csrftoken", this.cookies());
  }

  /** Sends a request and returns the raw successful response. */
  private async send(path: string, options: RequestOptions): Promise<Response> {
    const method = options.method ?? "GET";
    const headers: Record<string, string> = { Accept: "application/json" };
    let body: BodyInit | undefined;
    if (options.body instanceof FormData) body = options.body;
    else if (options.body !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(options.body);
    }
    if (UNSAFE.has(method)) {
      const token = await this.csrfToken();
      if (token) headers["X-CSRFToken"] = token;
    }
    let response: Response;
    try {
      response = await this.fetchImpl(buildUrl(path, options.query), {
        method,
        headers,
        body,
        credentials: "same-origin",
        signal: options.signal,
      });
    } catch (error) {
      if (error instanceof DOMException && error.name === "AbortError") throw error;
      throw new ApiError("network", fallbackMessage("network"));
    }
    if (!response.ok) throw await errorFromResponse(response);
    return response;
  }

  private async json<S extends z.ZodType>(
    schema: S,
    path: string,
    options: RequestOptions = {},
  ): Promise<z.infer<S>> {
    const response = await this.send(path, options);
    let body: unknown;
    try {
      body = await response.json();
    } catch {
      throw new ApiError("invalid_response", fallbackMessage("invalid_response"), {
        status: response.status,
      });
    }
    const parsed = schema.safeParse(body);
    if (!parsed.success) {
      throw new ApiError("invalid_response", fallbackMessage("invalid_response"), {
        status: response.status,
      });
    }
    return parsed.data;
  }

  private async list<S extends z.ZodType>(schema: S, path: string, options: RequestOptions = {}) {
    const data = await this.json(listOf(schema), path, options);
    return data.results as z.infer<S>[];
  }

  private async noContent(path: string, options: RequestOptions): Promise<void> {
    await this.send(path, options);
  }

  // Session
  me = () => this.json(meSchema, "auth/me");
  login = (input: { email: string; password: string }) =>
    this.json(meSchema, "auth/login", { method: "POST", body: input });
  signup = (input: { email: string; password: string; name: string }) =>
    this.json(meSchema, "auth/signup", { method: "POST", body: input });
  logout = () => this.noContent("auth/logout", { method: "POST" });

  // Cases
  searchCases = (params: CaseSearchParams, signal?: AbortSignal) =>
    this.list(caseSummarySchema, "cases", { query: { ...params }, signal });
  recentCases = () => this.list(caseSummarySchema, "cases/recent");
  latestCases = (limit?: number) => this.list(caseSummarySchema, "cases/latest", { query: { limit } });
  getCase = (id: string) => this.json(caseSchema, `cases/${idSegment(id)}`);
  createCase: AthenaApi["createCase"] = (input) =>
    this.json(caseSchema, "cases", { method: "POST", body: input });
  updateCase: AthenaApi["updateCase"] = (id, patch) =>
    this.json(caseSchema, `cases/${idSegment(id)}`, { method: "PATCH", body: patch });
  deleteCase = (id: string, expectedVersion?: number) =>
    this.noContent(`cases/${idSegment(id)}`, { method: "DELETE", query: { expected_version: expectedVersion } });
  moveCase = (id: string, stepId: string, expectedVersion: number) =>
    this.json(caseSchema, `cases/${idSegment(id)}/step`, {
      method: "POST",
      body: { step: stepId, expected_version: expectedVersion },
    });
  history = (entity: EntityType, id: string) =>
    this.list(auditEventSchema, `${HISTORY_PATH[entity]}/${idSegment(id)}/history`);

  // Users
  searchUsers: AthenaApi["searchUsers"] = (params, signal) =>
    this.list(userSchema, "users", { query: { ...params }, signal });
  recentUsers = () => this.list(userSchema, "users/recent");
  getUser = (id: string) => this.json(userSchema, `users/${idSegment(id)}`);
  updateUser: AthenaApi["updateUser"] = (id, patch) =>
    this.json(userSchema, `users/${idSegment(id)}`, { method: "PATCH", body: patch });
  setRole: AthenaApi["setRole"] = (id, role) =>
    this.json(userSchema, `users/${idSegment(id)}/role`, { method: "PUT", body: { role } });
  userCases = (id: string) => this.list(caseSummarySchema, `users/${idSegment(id)}/cases`);
  avatarUrl = (id: string, version: number | null) =>
    version === null ? null : buildUrl(`users/${idSegment(id)}/avatar`, { v: version });
  uploadAvatar = (id: string, file: Blob) => {
    const form = new FormData();
    form.append("image", file);
    return this.json(userSchema, `users/${idSegment(id)}/avatar`, { method: "PUT", body: form });
  };
  removeAvatar = (id: string) => this.noContent(`users/${idSegment(id)}/avatar`, { method: "DELETE" });

  // Projects
  searchProjects: AthenaApi["searchProjects"] = (params = {}) =>
    this.list(projectSchema, "projects", { query: { q: params.q, mine: params.mine || undefined } });
  getProject = (id: string) => this.json(projectSchema, `projects/${idSegment(id)}`);
  /** The create endpoint takes no tags, so tags are applied with a follow-up PATCH. */
  createProject: AthenaApi["createProject"] = async ({ tags, ...input }) => {
    const created = await this.json(projectSchema, "projects", { method: "POST", body: input });
    if (!tags.length) return created;
    return this.updateProject(created.id, { tags, expected_version: created.version });
  };
  updateProject: AthenaApi["updateProject"] = (id, patch) =>
    this.json(projectSchema, `projects/${idSegment(id)}`, { method: "PATCH", body: patch });
  deleteProject = (id: string) => this.noContent(`projects/${idSegment(id)}`, { method: "DELETE" });
  getBoard = (projectId: string) => this.json(boardSchema, `projects/${idSegment(projectId)}/board`);
  addMember = async (projectId: string, userId: string) => {
    await this.json(changedSchema, `projects/${idSegment(projectId)}/members/${idSegment(userId)}`, {
      method: "POST",
    });
    return this.getProject(projectId);
  };
  removeMember = async (projectId: string, userId: string) => {
    await this.json(changedSchema, `projects/${idSegment(projectId)}/members/${idSegment(userId)}`, {
      method: "DELETE",
    });
    return this.getProject(projectId);
  };

  // Tags
  searchTags: AthenaApi["searchTags"] = (params = {}) =>
    this.list(tagSchema, "tags", { query: { ...params } });
  createTag: AthenaApi["createTag"] = (input) => this.json(tagSchema, "tags", { method: "POST", body: input });
  updateTag: AthenaApi["updateTag"] = (id, patch) =>
    this.json(tagSchema, `tags/${idSegment(id)}`, { method: "PATCH", body: patch });
  listCategories = () => this.list(tagCategorySchema, "tag-categories");
  createCategory: AthenaApi["createCategory"] = (input) =>
    this.json(tagCategorySchema, "tag-categories", { method: "POST", body: input });
  updateCategory: AthenaApi["updateCategory"] = (id, patch) =>
    this.json(tagCategorySchema, `tag-categories/${idSegment(id)}`, { method: "PATCH", body: patch });

  // Custom fields
  listAttributes: AthenaApi["listAttributes"] = (entity) =>
    this.list(attributeDefinitionSchema, "attributes", { query: { entity, include_inactive: true } });
  createAttribute: AthenaApi["createAttribute"] = (input) =>
    this.json(attributeDefinitionSchema, "attributes", { method: "POST", body: input });
  updateAttribute: AthenaApi["updateAttribute"] = (id, patch) =>
    this.json(attributeDefinitionSchema, `attributes/${idSegment(id)}`, { method: "PATCH", body: patch });
  attributeUsage = async (id: string) => (await this.json(attributeUsageSchema, `attributes/${idSegment(id)}/usage`)).records;
  removeAttribute = async (id: string, confirmRecords?: number) =>
    (
      await this.json(attributeRemovedSchema, `attributes/${idSegment(id)}`, {
        method: "DELETE",
        query: { confirm_records: confirmRecords },
      })
    ).values_deleted;
}
