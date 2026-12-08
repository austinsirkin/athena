/**
 * Runtime schemas for every payload the Athena API returns.
 *
 * The TypeScript types used across the UI are inferred from these schemas, so
 * the compile-time types and the runtime checks can never drift apart. The
 * HTTP client validates every response against them; anything unexpected
 * becomes a typed `ApiError` instead of an `undefined` deep in a component.
 */
import { z } from "zod";

export const ROLES = ["reader", "creator", "admin"] as const;
export const roleSchema = z.enum(ROLES);
export type Role = z.infer<typeof roleSchema>;

export const ENTITY_TYPES = ["case", "user", "project"] as const;
export const entityTypeSchema = z.enum(ENTITY_TYPES);
export type EntityType = z.infer<typeof entityTypeSchema>;

/** Public ids: a type letter plus ten Crockford base32 characters. */
export const PUBLIC_ID_PATTERN = /^[CUPTGA][0-9A-HJKMNP-TV-Z]{10}$/;
const publicId = z.string().min(1);

const timestamp = z.string().min(1);

export const userRefSchema = z.object({
  id: publicId,
  name: z.string(),
});
export type UserRef = z.infer<typeof userRefSchema>;

export const projectRefSchema = z.object({
  id: publicId,
  name: z.string(),
});
export type ProjectRef = z.infer<typeof projectRefSchema>;

export const workflowRefSchema = z.object({
  id: publicId,
  name: z.string(),
});
export type WorkflowRef = z.infer<typeof workflowRefSchema>;

export const categoryRefSchema = z.object({
  id: publicId,
  name: z.string(),
  exclusive: z.boolean(),
});
export type CategoryRef = z.infer<typeof categoryRefSchema>;

export const tagSchema = z.object({
  id: publicId,
  name: z.string(),
  color: z.string(),
  description: z.string().optional().default(""),
  position: z.number().optional().default(0),
  is_active: z.boolean().optional().default(true),
  /** Review step: only Admins move cases into it (the last step always needs one). */
  requires_admin: z.boolean().optional().default(false),
  category: categoryRefSchema.nullable(),
});
export type Tag = z.infer<typeof tagSchema>;

export const tagCategorySchema = z.object({
  id: publicId,
  name: z.string(),
  description: z.string().optional().default(""),
  exclusive: z.boolean(),
  restricted: z.boolean(),
  applies_to_cases: z.boolean(),
  applies_to_users: z.boolean(),
  applies_to_projects: z.boolean(),
  position: z.number().optional().default(0),
  tags: z.array(tagSchema),
});
export type TagCategory = z.infer<typeof tagCategorySchema>;

export const APPLIES_TO_KEY = {
  case: "applies_to_cases",
  user: "applies_to_users",
  project: "applies_to_projects",
} as const satisfies Record<EntityType, keyof TagCategory>;

export function categoryAppliesTo(category: TagCategory, entity: EntityType): boolean {
  return category[APPLIES_TO_KEY[entity]] === true;
}

/**
 * A review workflow is an exclusive category used on cases with at least one
 * active step. Projects must pick one; its steps are the board's columns.
 * Mirrors `projects.workflows.resolve_workflow` in the API.
 */
export function isReviewWorkflow(category: TagCategory): boolean {
  return category.exclusive && category.applies_to_cases && category.tags.some((t) => t.is_active);
}

export const DATA_TYPES = ["text", "long_text", "number", "boolean", "date", "datetime", "choice"] as const;
export const dataTypeSchema = z.enum(DATA_TYPES);
export type DataType = z.infer<typeof dataTypeSchema>;

export const attributeDefinitionSchema = z.object({
  id: publicId,
  entity_type: entityTypeSchema,
  key: z.string(),
  label: z.string(),
  help_text: z.string().optional().default(""),
  data_type: dataTypeSchema,
  choices: z.array(z.string()).nullable().optional().transform((v) => v ?? []),
  is_required: z.boolean(),
  is_active: z.boolean().optional().default(true),
  position: z.number().optional().default(0),
});
export type AttributeDefinition = z.infer<typeof attributeDefinitionSchema>;

/** Custom field values. Numbers may arrive as exact decimal strings. */
export const attributeValueSchema = z.union([z.string(), z.number(), z.boolean(), z.null()]);
export type AttributeValue = z.infer<typeof attributeValueSchema>;
export const attributesSchema = z.record(z.string(), attributeValueSchema);
export type Attributes = z.infer<typeof attributesSchema>;

export const mePermissionsSchema = z.object({
  can_create_cases: z.boolean(),
  can_edit_cases: z.boolean(),
  can_delete_cases: z.boolean(),
  is_admin: z.boolean(),
});

/** The signed-in user, from auth/me, login and signup. */
export const meSchema = z.object({
  id: publicId,
  email: z.string(),
  name: z.string(),
  bio: z.string().optional().default(""),
  role: roleSchema,
  date_joined: timestamp.optional().default(""),
  has_avatar: z.boolean().optional().default(false),
  avatar_version: z.number().nullable().optional().default(null),
  permissions: mePermissionsSchema.optional(),
});
export type Me = z.infer<typeof meSchema>;

/**
 * Any user. `email` and `attributes` are null unless the viewer is that user
 * or an Admin; `notes` is null unless the viewer is an Admin.
 */
export const userSchema = z.object({
  id: publicId,
  name: z.string(),
  bio: z.string().optional().default(""),
  role: roleSchema,
  is_active: z.boolean().optional().default(true),
  date_joined: timestamp.optional().default(""),
  has_avatar: z.boolean().optional().default(false),
  avatar_version: z.number().nullable().optional().default(null),
  tags: z.array(tagSchema).optional().default([]),
  email: z.string().nullable().optional().default(null),
  notes: z.string().nullable().optional().default(null),
  attributes: attributesSchema.nullable().optional().default(null),
});
export type User = z.infer<typeof userSchema>;

export const casePermissionsSchema = z.object({
  can_edit: z.boolean(),
  can_delete: z.boolean(),
});
export type CasePermissions = z.infer<typeof casePermissionsSchema>;

export const caseSummarySchema = z.object({
  id: publicId,
  title: z.string(),
  project: projectRefSchema.nullable(),
  assignee: userRefSchema.nullable(),
  updated_at: timestamp,
  created_at: timestamp,
  /** Sent with every case; the board uses it to move cards safely. */
  version: z.number().int().positive(),
  tags: z.array(tagSchema).optional().default([]),
});
export type CaseSummary = z.infer<typeof caseSummarySchema>;

/** Where a case stands in its project's review workflow. The last step is
 * the approval: only Admins move a case there, and only from the step before. */
export const reviewStatusSchema = z.object({
  workflow: workflowRefSchema,
  step: tagSchema.nullable(),
  next_step: tagSchema.nullable(),
  complete: z.boolean(),
  next_needs_admin: z.boolean(),
  can_advance: z.boolean(),
});
export type ReviewStatus = z.infer<typeof reviewStatusSchema>;

export const caseSchema = caseSummarySchema.extend({
  description: z.string(),
  created_by: userRefSchema,
  updated_by: userRefSchema,
  attributes: attributesSchema,
  permissions: casePermissionsSchema.optional(),
  /** Null when the case is in no project; absent on list rows. */
  review: reviewStatusSchema.nullable().optional(),
});
export type Case = z.infer<typeof caseSchema>;

export const projectSchema = z.object({
  id: publicId,
  name: z.string(),
  description: z.string(),
  is_archived: z.boolean().optional().default(false),
  workflow: workflowRefSchema,
  created_at: timestamp,
  updated_at: timestamp,
  version: z.number().int().positive(),
  /** Present on project detail; null in lists. */
  members: z.array(userRefSchema).nullable().optional().default(null),
  tags: z.array(tagSchema).optional().default([]),
  attributes: attributesSchema.optional().default({}),
});
export type Project = z.infer<typeof projectSchema>;

export const boardColumnSchema = z.object({
  /** null: cases that are not at any step of the workflow yet. */
  step: tagSchema.nullable(),
  total: z.number().int().nonnegative(),
  cases: z.array(caseSummarySchema),
});
export type BoardColumn = z.infer<typeof boardColumnSchema>;

export const boardSchema = z.object({
  project: projectRefSchema,
  workflow: workflowRefSchema,
  columns: z.array(boardColumnSchema),
});
export type Board = z.infer<typeof boardSchema>;

export const attributeRemovedSchema = z.object({ values_deleted: z.number().int().nonnegative() });
export const attributeUsageSchema = z.object({ records: z.number().int().nonnegative() });

export const auditEventSchema = z.object({
  action: z.string(),
  actor: userRefSchema.nullable(),
  occurred_at: timestamp,
  version: z.number().nullable().optional().default(null),
  /**
   * Field diffs are `{field: {from, to}}`; custom fields nest one level
   * deeper (`attributes: {key: {from, to}}`); tag events carry
   * `{name, tag}`. Kept loose so new event shapes never break the page.
   */
  changes: z
    .record(z.string(), z.unknown())
    .nullable()
    .optional()
    .transform((v) => v ?? {}),
});
export type AuditEvent = z.infer<typeof auditEventSchema>;

export const changedSchema = z.object({ changed: z.boolean() });

export const listOf = <T extends z.ZodType>(item: T) => z.object({ results: z.array(item) });

export const errorBodySchema = z.object({
  code: z.string(),
  message: z.string(),
  field_errors: z.record(z.string(), z.union([z.array(z.string()), z.string()])).optional(),
});
