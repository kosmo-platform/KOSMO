import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import type { Session, User } from "@supabase/supabase-js";
import { useQueryClient } from "@tanstack/react-query";
import { supabase } from "@/integrations/supabase/client";
import { clearUserSessionStorage } from "@/lib/storage";
import {
  AUTH_CHANGE_EVENT,
  AUTH_SESSION_KEY,
  readAuthSession,
  saveAuthSession,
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
  const [loading, setLoading] = useState<boolean>(() => !readAuthSession());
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
      setLoading(false);
    }

    // 2. Listen for custom auth change event from auth.tsx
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

    // 3. Only query Supabase client if explicitly running in Supabase mode
    const isSupabaseMode = import.meta.env.VITE_AUTH_PROVIDER === "supabase";
    if (!isSupabaseMode) {
      setLoading(false);
      return () => {
        window.removeEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
        window.removeEventListener("storage", handleStorageChange);
      };
    }

    let unsubscribe: (() => void) | undefined;
    try {
      const { data: sub } = supabase.auth.onAuthStateChange((event, s) => {
        if (signingOutRef.current) return;
        if (event === "SIGNED_OUT") {
          if (!readAuthSession()) handleAuthChange();
          setLoading(false);
          return;
        }
        if (s) {
          saveAuthSession(s);
        }
        setLoading(false);
      });
      unsubscribe = () => sub.subscription.unsubscribe();

      supabase.auth
        .getSession()
        .then(({ data }) => {
          if (signingOutRef.current) return;
          if (data.session) {
            saveAuthSession(data.session);
          } else if (!readAuthSession()) {
            handleAuthChange();
          }
          setLoading(false);
        })
        .catch(() => {
          setLoading(false);
        });
    } catch {
      setLoading(false);
    }

    return () => {
      window.removeEventListener(AUTH_CHANGE_EVENT, handleAuthChange);
      window.removeEventListener("storage", handleStorageChange);
      if (unsubscribe) unsubscribe();
    };
  }, [cleanupSession]);

  const signOut = async () => {
    signingOutRef.current = true;
    saveAuthSession(null);
    cleanupSession();
    setSession(null);
    if (import.meta.env.VITE_AUTH_PROVIDER === "supabase") {
      try {
        await supabase.auth.signOut();
      } catch {
        /* ignore */
      }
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
