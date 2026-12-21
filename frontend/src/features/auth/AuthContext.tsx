/* eslint-disable react-refresh/only-export-components */
import { createContext, useCallback, useContext, useEffect, useState, type ReactNode } from "react";
import { setUnauthorizedHandler } from "../../api/http";
import { authApi, type AuthUser } from "../../api/modules/controlPlane";

type AuthStatus = "loading" | "setup" | "unauthenticated" | "authenticated";

interface AuthContextValue {
  status: AuthStatus;
  user: AuthUser | null;
  error: string | null;
  setup: (bootstrapToken: string, username: string, password: string) => Promise<void>;
  login: (username: string, password: string) => Promise<void>;
  logout: () => Promise<void>;
  refresh: () => void;
}

const AuthContext = createContext<AuthContextValue>({
  status: "loading",
  user: null,
  error: null,
  setup: async () => {},
  login: async () => {},
  logout: async () => {},
  refresh: () => {},
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const [status, setStatus] = useState<AuthStatus>("loading");
  const [user, setUser] = useState<AuthUser | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);

  const refresh = useCallback(() => setVersion((v) => v + 1), []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setStatus("unauthenticated");
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    let active = true;
    setStatus("loading");
    setError(null);

    authApi
      .getSetupStatus()
      .then(async (res) => {
        if (!active) return;
        if (res.needs_setup) {
          setStatus("setup");
          return;
        }
        try {
          const me = await authApi.me();
          if (!active) return;
          setUser(me.user);
          setStatus("authenticated");
        } catch {
          if (!active) return;
          setUser(null);
          setStatus("unauthenticated");
        }
      })
      .catch((err: unknown) => {
        if (!active) return;
        setError(err instanceof Error ? err.message : "Backend unavailable.");
        setStatus("unauthenticated");
      });

    return () => {
      active = false;
    };
  }, [version]);

  const setup = useCallback(async (bootstrapToken: string, username: string, password: string) => {
    await authApi.setup(bootstrapToken, username, password);
    const session = await authApi.login(username, password);
    setUser(session.user);
    setStatus("authenticated");
  }, []);

  const login = useCallback(async (username: string, password: string) => {
    const session = await authApi.login(username, password);
    setUser(session.user);
    setStatus("authenticated");
  }, []);

  const logout = useCallback(async () => {
    try {
      await authApi.logout();
    } finally {
      setUser(null);
      setStatus("unauthenticated");
    }
  }, []);

  return (
    <AuthContext.Provider value={{ status, user, error, setup, login, logout, refresh }}>
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  return useContext(AuthContext);
}
