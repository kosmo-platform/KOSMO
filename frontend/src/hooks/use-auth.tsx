import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useQueryClient } from "@tanstack/react-query";
import { clearUserSessionStorage } from "@/lib/storage";
import { API_URL } from "@/lib/api/transport";
import {
  AUTH_CHANGE_EVENT,
  AUTH_SESSION_KEY,
  readAuthSession,
  saveAuthSession,
  type Session,
  type User,
} from "@/lib/api/session";
import { resetCodeGenState, hydrate } from "./use-codegen";

type AuthCtx = {
  user: User | null;
  session: Session | null;
  loading: boolean;
  signOut: () => Promise<void>;
};

const Ctx = createContext<AuthCtx>({
  user: null,
  session: null,
  loading: true,
  signOut: async () => {},
});

export function AuthProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [session, setSession] = useState<Session | null>(() => {
    const local = readAuthSession();
    if (local) {
      hydrate(local.user.id);
    }
    return local;
  });
  const [loading, setLoading] = useState<boolean>(false);
  const prevUserIdRef = useRef<string | null>(session?.user?.id ?? null);
  const signingOutRef = useRef(false);

  const cleanupSession = useCallback(() => {
    clearUserSessionStorage();
    resetCodeGenState();
    queryClient.clear();
  }, [queryClient]);

  useEffect(() => {
    // 1. Synchronize from local storage if available
    const local = readAuthSession();
    if (local) {
      prevUserIdRef.current = local.user.id;
      hydrate(local.user.id);
      setSession(local);
    }
    setLoading(false);

    // 2. Listen for custom auth change event
    const handleAuthChange = () => {
      const fresh = readAuthSession();
      const currentUserId = fresh?.user.id ?? null;
      if (prevUserIdRef.current !== currentUserId) {
        if (prevUserIdRef.current) {
          cleanupSession();
          // Preserve the new login while purging the previous user's data.
          if (fresh) localStorage.setItem(AUTH_SESSION_KEY, JSON.stringify(fresh));
        }
        if (currentUserId) hydrate(currentUserId);
      }
      prevUserIdRef.current = currentUserId;
      setSession(fresh);
      setLoading(false);
    };
    const handleStorageChange = (event: StorageEvent) => {
      if (event.key === AUTH_SESSION_KEY || event.key === null) handleAuthChange();
    };
    window.addEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
    window.addEventListener("storage", handleStorageChange);

    return () => {
      window.removeEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
      window.removeEventListener("storage", handleStorageChange);
    };
  }, [cleanupSession]);

  const signOut = async () => {
    if (signingOutRef.current) return;
    signingOutRef.current = true;
    try {
      await fetch(`${API_URL}/auth/logout`, { method: "POST", credentials: "include" });
    } catch {
      // Local logout remains valid even when the network is unavailable.
    } finally {
      saveAuthSession(null);
      cleanupSession();
      setSession(null);
      signingOutRef.current = false;
    }
  };

  return (
    <Ctx.Provider value={{ user: session?.user ?? null, session, loading, signOut }}>
      {children}
    </Ctx.Provider>
  );
}

export function useAuth() {
  return useContext(Ctx);
}
