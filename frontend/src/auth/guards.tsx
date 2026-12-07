import type { ReactNode } from "react";
import { Navigate, useLocation, useSearchParams } from "react-router";

import type { Role } from "../api/schemas";
import { Spinner } from "../components/Feedback";
import { ForbiddenPage } from "../pages/ErrorPages";
import { useAuth } from "./AuthContext";
import { hasRole } from "./roles";

/** Renders children only for a signed-in user; otherwise sends them to sign in. */
export function RequireAuth({ children }: { children: ReactNode }) {
  const { state } = useAuth();
  const location = useLocation();
  if (state.status === "loading") return <Spinner label="Checking your session" fullPage />;
  if (state.status === "signed_out") {
    const next = location.pathname + location.search;
    return <Navigate to={`/login?next=${encodeURIComponent(next)}`} replace />;
  }
  return <>{children}</>;
}

/** Renders children only when the user's role is at least `role`. */
export function RequireRole({ role, children }: { role: Role; children: ReactNode }) {
  const { user } = useAuth();
  if (!hasRole(user?.role, role)) return <ForbiddenPage />;
  return <>{children}</>;
}

/**
 * Keeps signed-in users off the sign-in and sign-up pages, sending them to
 * the (same-site) page they were originally heading for.
 */
export function RedirectIfSignedIn({ children }: { children: ReactNode }) {
  const { state } = useAuth();
  const [params] = useSearchParams();
  if (state.status === "loading") return <Spinner label="Checking your session" fullPage />;
  if (state.status === "signed_in") return <Navigate to={safeNextPath(params.get("next"))} replace />;
  return <>{children}</>;
}

/** Only allow same-site relative paths as a post-login destination. */
export function safeNextPath(next: string | null): string {
  if (!next || !next.startsWith("/") || next.startsWith("//") || next.startsWith("/\\")) return "/";
  return next;
}
