/**
 * AuthContext — JWT-backed auth state backed by AsyncStorage.
 *
 * Session lifecycle:
 *   1. On mount, read the stored JWT. If present, call /auth/me. If 401, clear
 *      the token and fall back to logged-out state (never crash).
 *   2. login() / signup() write the token via api.setToken() and then populate
 *      `user` via /auth/me.
 *   3. logout() clears the token and resets user.
 *
 * All API calls inside this context rely on api.ts, which reads the token from
 * AsyncStorage on every request, so callers never have to pass tokens.
 */
import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import * as api from "../lib/api";
import { registerPushToken, unregisterPushToken } from "../lib/push";
import type { User } from "../lib/types";

interface AuthState {
  user: User | null;
  loading: boolean;
  error: string | null;
}

interface AuthContextValue extends AuthState {
  signup: (
    email: string,
    password: string,
    fullName?: string
  ) => Promise<User>;
  login: (email: string, password: string) => Promise<User>;
  logout: () => Promise<void>;
  refreshMe: () => Promise<User | null>;
  verifyEmail: (token: string) => Promise<boolean>;
  resendVerification: (email: string) => Promise<void>;
  clearError: () => void;
}

const Ctx = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const clearError = useCallback(() => setError(null), []);

  const refreshMe = useCallback(async (): Promise<User | null> => {
    const token = await api.getToken();
    if (!token) {
      setUser(null);
      return null;
    }
    try {
      const u = await api.me();
      setUser(u);
      return u;
    } catch (e: unknown) {
      // Critical: if /auth/me returns 401 we clear the token and treat the
      // user as logged-out rather than propagating the error.
      if (e instanceof api.ApiError && e.status === 401) {
        await api.clearToken();
        setUser(null);
        return null;
      }
      // Network error or other — keep token, surface a soft error but still
      // leave user as null so UI treats session as not ready.
      setUser(null);
      return null;
    }
  }, []);

  // On mount: bootstrap session from storage.
  useEffect(() => {
    let cancelled = false;
    (async () => {
      setLoading(true);
      try {
        await refreshMe();
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [refreshMe]);

  const login = useCallback(
    async (email: string, password: string): Promise<User> => {
      setError(null);
      try {
        const tok = await api.login({ email, password });
        await api.setToken(tok.access_token);
        const u = await api.me();
        setUser(u);
        // Fire-and-forget: push registration must never block the login
        // happy path. The push module swallows its own errors.
        void registerPushToken();
        return u;
      } catch (e: unknown) {
        const msg = e instanceof Error ? e.message : "Login failed";
        setError(msg);
        throw e;
      }
    },
    []
  );

  const signup = useCallback(
    async (
      email: string,
      password: string,
      fullName?: string
    ): Promise<User> => {
      setError(null);
      try {
        const u = await api.signup({
          email,
          password,
          full_name: fullName,
        });
        // Backend does not auto-login on signup — user must verify email first.
        return u;
      } catch (e: unknown) {
        const msg = e instanceof Error ? e.message : "Signup failed";
        setError(msg);
        throw e;
      }
    },
    []
  );

  const logout = useCallback(async () => {
    try {
      // Best-effort: clear the FCM token server-side + locally before we
      // drop the JWT. Fire-and-forget — logout must always succeed.
      void unregisterPushToken();
      // Best-effort server-side logout; ignore failures.
      await api.logout().catch(() => undefined);
    } finally {
      await api.clearToken();
      setUser(null);
    }
  }, []);

  const verifyEmail = useCallback(async (token: string) => {
    try {
      await api.verifyEmail(token);
      return true;
    } catch {
      return false;
    }
  }, []);

  const resendVerification = useCallback(async (email: string) => {
    await api.resendVerification(email);
  }, []);

  const value = useMemo<AuthContextValue>(
    () => ({
      user,
      loading,
      error,
      login,
      signup,
      logout,
      refreshMe,
      verifyEmail,
      resendVerification,
      clearError,
    }),
    [
      user,
      loading,
      error,
      login,
      signup,
      logout,
      refreshMe,
      verifyEmail,
      resendVerification,
      clearError,
    ]
  );

  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useAuth must be inside AuthProvider");
  return ctx;
}
