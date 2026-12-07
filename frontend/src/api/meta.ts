/** Typed, failure-tolerant client for GET /api/v1/meta. */

export interface Meta {
  name: string;
  version: string;
}

export type Result<T> = { ok: true; value: T } | { ok: false; error: string };

export function isMeta(value: unknown): value is Meta {
  if (typeof value !== "object" || value === null) return false;
  const record = value as Record<string, unknown>;
  return typeof record.name === "string" && typeof record.version === "string";
}

export async function fetchMeta(fetchImpl: typeof fetch = fetch): Promise<Result<Meta>> {
  let response: Response;
  try {
    response = await fetchImpl("/api/v1/meta", {
      headers: { Accept: "application/json" },
      credentials: "same-origin",
    });
  } catch {
    return { ok: false, error: "Network error" };
  }
  if (!response.ok) return { ok: false, error: `HTTP ${response.status}` };
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return { ok: false, error: "Invalid JSON" };
  }
  return isMeta(body) ? { ok: true, value: body } : { ok: false, error: "Unexpected response" };
}
