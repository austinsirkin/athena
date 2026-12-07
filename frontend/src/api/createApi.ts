import type { AthenaApi } from "./client";
import { HttpApi } from "./http";

export type ApiMode = "http" | "mock";

export function apiModeFrom(value: string | undefined): ApiMode {
  return value === "mock" ? "mock" : "http";
}

/**
 * Chooses the API implementation. The mock (and its demo data) is loaded
 * only in mock mode, so it is never part of the production bundle's
 * critical path.
 */
export async function createApi(mode: ApiMode): Promise<AthenaApi> {
  if (mode === "http") return new HttpApi();
  const [{ MockApi }, { seedDemo }] = await Promise.all([import("./mock/MockApi"), import("./mock/seed")]);
  const api = new MockApi({ latency: 150 });
  await seedDemo(api);
  return api;
}
