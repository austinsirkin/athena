/**
 * Session state for the whole app. The server session cookie is the source
 * of truth; this only mirrors who is signed in. Role checks here decide what
 * the UI shows, and the API enforces every one of them again.
 */
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { useApi } from "../api/ApiContext";
import type { LoginInput, SignupInput } from "../api/client";
import { isApiError } from "../api/errors";
import type { Me } from "../api/schemas";

export type AuthState =
  | { status: "loading" }
  | { status: "signed_out"; error?: string }
  | { status: "signed_in"; user: Me };

interface AuthContextValue {
  state: AuthState;
  user: Me | null;
  login(input: LoginInput): Promise<Me>;
  signup(input: SignupInput): Promise<Me>;
  logout(): Promise<void>;
  /** Replace the cached current user after the profile is edited. */
  setUser(user: Me): void;
  refresh(): Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const api = useApi();
  const [state, setState] = useState<AuthState>({ status: "loading" });

  const refresh = useCallback(async () => {
    try {
      const user = await api.me();
      setState({ status: "signed_in", user });
    } catch (error) {
      if (isApiError(error) && (error.kind === "unauthenticated" || error.kind === "forbidden")) {
        setState({ status: "signed_out" });
      } else {
        setState({ status: "signed_out", error: "We couldn't check your session. Please sign in." });
      }
    }
  }, [api]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const login = useCallback(
    async (input: LoginInput) => {
      const user = await api.login(input);
      setState({ status: "signed_in", user });
      return user;
    },
    [api],
  );

  const signup = useCallback(
    async (input: SignupInput) => {
      const user = await api.signup(input);
      setState({ status: "signed_in", user });
      return user;
    },
    [api],
  );

  const logout = useCallback(async () => {
    try {
      await api.logout();
    } finally {
      // Even if the request fails, forget the user locally.
      setState({ status: "signed_out" });
    }
  }, [api]);

  const setUser = useCallback((user: Me) => setState({ status: "signed_in", user }), []);

  const value = useMemo<AuthContextValue>(
    () => ({
      state,
      user: state.status === "signed_in" ? state.user : null,
      login,
      signup,
      logout,
      setUser,
      refresh,
    }),
    [state, login, signup, logout, setUser, refresh],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside <AuthProvider>");
  return value;
}

/** The signed-in user; only for components rendered behind `RequireAuth`. */
export function useCurrentUser(): Me {
  const { user } = useAuth();
  if (!user) throw new Error("useCurrentUser used without a signed-in user");
  return user;
}
