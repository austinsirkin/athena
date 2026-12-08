/** One error type for every failure the UI can see from the API layer. */

export type FieldErrors = Record<string, string[]>;

export type ApiErrorKind =
  | "network" // the request never got an answer
  | "unauthenticated" // 401: not signed in or session expired
  | "forbidden" // 403: signed in but role too low
  | "not_found" // 404
  | "validation" // 400 with field errors
  | "conflict" // 409: duplicate, stale version, last admin, ...
  | "throttled" // 429
  | "server" // 5xx
  | "invalid_response"; // answer did not match the contract

export class ApiError extends Error {
  readonly kind: ApiErrorKind;
  readonly code: string;
  readonly status: number | null;
  readonly fieldErrors: FieldErrors;

  constructor(
    kind: ApiErrorKind,
    message: string,
    options: { code?: string; status?: number | null; fieldErrors?: FieldErrors } = {},
  ) {
    super(message);
    this.name = "ApiError";
    this.kind = kind;
    this.code = options.code ?? kind;
    this.status = options.status ?? null;
    this.fieldErrors = options.fieldErrors ?? {};
  }
}

export const isApiError = (value: unknown): value is ApiError => value instanceof ApiError;

const FALLBACK_MESSAGES: Record<ApiErrorKind, string> = {
  network: "Can't reach the server. Check your connection and try again.",
  unauthenticated: "Your session has ended. Please sign in again.",
  forbidden: "You don't have permission to do that.",
  not_found: "We couldn't find that.",
  validation: "Please correct the highlighted fields.",
  conflict: "That change conflicts with the current data.",
  throttled: "Too many attempts. Please wait a moment and try again.",
  server: "Something went wrong on the server. Please try again.",
  invalid_response: "The server sent an unexpected answer. Please try again.",
};

export function kindForStatus(status: number): ApiErrorKind {
  if (status === 400 || status === 422) return "validation";
  if (status === 401) return "unauthenticated";
  if (status === 403) return "forbidden";
  if (status === 404) return "not_found";
  if (status === 409) return "conflict";
  if (status === 429) return "throttled";
  return "server";
}

/** A message that is always safe and useful to show, whatever was thrown. */
export function errorMessage(error: unknown): string {
  if (isApiError(error)) return error.message || FALLBACK_MESSAGES[error.kind];
  return FALLBACK_MESSAGES.server;
}

export const fallbackMessage = (kind: ApiErrorKind) => FALLBACK_MESSAGES[kind];
