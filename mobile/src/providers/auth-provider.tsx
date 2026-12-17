import * as SecureStore from "expo-secure-store";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type PropsWithChildren } from "react";
import { api, ApiError, type Profile, type User } from "../lib/api";

const TOKEN_KEY = "chatpilot.session.v1";

type AuthPayload = { access_token: string; token_type: "bearer"; expires_in: number; user: User };
type AuthContextValue = {
  token: string | null;
  user: User | null;
  profile: Profile | null;
  isReady: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signUp: (input: { email: string; password: string; name: string; workspaceName: string }) => Promise<void>;
  signOut: () => Promise<void>;
  request: <T>(path: string, init?: RequestInit) => Promise<T>;
  refreshProfile: () => Promise<Profile>;
};

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: PropsWithChildren) {
  const [token, setToken] = useState<string | null>(null);
  const [user, setUser] = useState<User | null>(null);
  const [profile, setProfile] = useState<Profile | null>(null);
  const [isReady, setIsReady] = useState(false);

  const clearSession = useCallback(async () => {
    try {
      await SecureStore.deleteItemAsync(TOKEN_KEY);
    } finally {
      setToken(null);
      setUser(null);
      setProfile(null);
    }
  }, []);

  useEffect(() => {
    let active = true;
    void SecureStore.getItemAsync(TOKEN_KEY)
      .then((storedToken) => {
        if (!active) return;
        setToken(storedToken);
        setIsReady(true);
        if (storedToken) {
          void api<Profile>("/api/auth/me", storedToken)
            .then((nextProfile) => {
              if (active) {
                setProfile(nextProfile);
                setUser(nextProfile.user);
              }
            })
            .catch((error: unknown) => {
              if (active && error instanceof ApiError && error.status === 401) {
                void clearSession();
              }
            });
        }
      })
      .catch(() => {
        if (active) {
          setToken(null);
          setIsReady(true);
        }
      });
    return () => { active = false; };
  }, [clearSession]);

  const acceptSession = useCallback(async (payload: AuthPayload) => {
    await SecureStore.setItemAsync(TOKEN_KEY, payload.access_token);
    setToken(payload.access_token);
    setUser(payload.user);
    setProfile(null);
    const nextProfile = await api<Profile>("/api/auth/me", payload.access_token).catch(() => null);
    if (nextProfile) setProfile(nextProfile);
  }, []);

  const signIn = useCallback(async (email: string, password: string) => {
    const payload = await api<AuthPayload>("/api/mobile/auth/login", null, {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
    await acceptSession(payload);
  }, [acceptSession]);

  const signUp = useCallback(async (input: { email: string; password: string; name: string; workspaceName: string }) => {
    const payload = await api<AuthPayload>("/api/mobile/auth/signup", null, {
      method: "POST",
      body: JSON.stringify({
        email: input.email,
        password: input.password,
        name: input.name,
        workspace_name: input.workspaceName,
      }),
    });
    await acceptSession(payload);
  }, [acceptSession]);

  const request = useCallback(async <T,>(path: string, init: RequestInit = {}) => {
    if (!token) throw new ApiError("Your session has expired. Sign in again.", 401, "unauthenticated");
    try {
      return await api<T>(path, token, init);
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) await clearSession();
      throw error;
    }
  }, [clearSession, token]);

  const refreshProfile = useCallback(async () => {
    const nextProfile = await request<Profile>("/api/auth/me");
    setProfile(nextProfile);
    setUser(nextProfile.user);
    return nextProfile;
  }, [request]);

  const signOut = useCallback(async () => {
    try {
      if (token) {
        await api("/api/mobile/auth/logout", token, { method: "POST" });
      }
    } catch {
      // Local credentials are cleared even when the server cannot be reached.
    } finally {
      await clearSession();
    }
  }, [clearSession, token]);

  const value = useMemo(() => ({ token, user, profile, isReady, signIn, signUp, signOut, request, refreshProfile }), [
    token, user, profile, isReady, signIn, signUp, signOut, request, refreshProfile,
  ]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const value = useContext(AuthContext);
  if (!value) throw new Error("useAuth must be used inside AuthProvider");
  return value;
}

