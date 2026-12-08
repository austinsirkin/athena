import { useCallback, useEffect, useRef, useState } from "react";

import { errorMessage, isApiError, type ApiError } from "../api/errors";

/** `value`, but only after it has stopped changing for `delay` ms. */
export function useDebouncedValue<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

export type AsyncState<T> =
  | { status: "loading"; data?: undefined; error?: undefined }
  | { status: "success"; data: T; error?: undefined }
  | { status: "error"; data?: undefined; error: ApiError | Error; message: string };

/**
 * Runs `load` on mount and whenever `deps` change; ignores stale answers.
 * `reload` runs it again; `setData` lets a page update the cached value
 * after a successful save.
 */
export function useAsync<T>(load: () => Promise<T>, deps: readonly unknown[]) {
  const [state, setState] = useState<AsyncState<T>>({ status: "loading" });
  const [tick, setTick] = useState(0);
  const loadRef = useRef(load);
  loadRef.current = load;

  useEffect(() => {
    let active = true;
    setState({ status: "loading" });
    loadRef.current().then(
      (data) => active && setState({ status: "success", data }),
      (error: unknown) => {
        if (!active) return;
        const err = error instanceof Error ? error : new Error(String(error));
        setState({ status: "error", error: err, message: errorMessage(error) });
      },
    );
    return () => {
      active = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick]);

  const reload = useCallback(() => setTick((t) => t + 1), []);
  const setData = useCallback((data: T) => setState({ status: "success", data }), []);
  return { state, reload, setData };
}

export function isNotFound(error: unknown): boolean {
  return isApiError(error) && error.kind === "not_found";
}
