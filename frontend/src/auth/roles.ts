import type { Role } from "../api/schemas";

const RANK: Record<Role, number> = { reader: 0, creator: 1, admin: 2 };

/** True when `role` is at least `minimum`. Unknown or missing roles get nothing. */
export function hasRole(role: Role | null | undefined, minimum: Role): boolean {
  if (!role || !(role in RANK)) return false;
  return RANK[role] >= RANK[minimum];
}

export const canCreateCases = (role: Role | null | undefined) => hasRole(role, "creator");
export const canEditCases = (role: Role | null | undefined) => hasRole(role, "creator");
export const isAdmin = (role: Role | null | undefined) => hasRole(role, "admin");
