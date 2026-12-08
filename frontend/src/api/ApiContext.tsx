import { createContext, useContext, type ReactNode } from "react";

import type { AthenaApi } from "./client";

const ApiContext = createContext<AthenaApi | null>(null);

export function ApiProvider({ api, children }: { api: AthenaApi; children: ReactNode }) {
  return <ApiContext.Provider value={api}>{children}</ApiContext.Provider>;
}

/** The API client for the current tree. Throws if used outside `ApiProvider`. */
export function useApi(): AthenaApi {
  const api = useContext(ApiContext);
  if (!api) throw new Error("useApi must be used inside <ApiProvider>");
  return api;
}
