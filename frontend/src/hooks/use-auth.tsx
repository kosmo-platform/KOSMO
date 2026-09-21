import { createContext, useContext, useEffect, useRef, useState, type ReactNode } from "react";
import type { Session, User } from "@supabase/supabase-js";
import { useQueryClient } from "@tanstack/react-query";
import { supabase } from "@/integrations/supabase/client";
import { clearUserSessionStorage } from "@/lib/storage";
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
  const loadLocalSession = (): Session | null => {
    if (typeof window === "undefined") return null;
    try {
      const raw = localStorage.getItem("kosmo_auth_session");
      if (!raw) return null;
      const parsed = JSON.parse(raw);
      if (parsed?.access_token && parsed?.user?.id) {
        return parsed as Session;
      }
    } catch {
      /* ignore */
    }
    return null;
  };

  const initialLocal = loadLocalSession();
  const [session, setSession] = useState<Session | null>(() => initialLocal);
  const [loading, setLoading] = useState<boolean>(() => !initialLocal);
  const prevUserIdRef = useRef<string | null>(initialLocal?.user?.id ?? null);

  const cleanupSession = () => {
    clearUserSessionStorage();
    resetCodeGenState();
    queryClient.clear();
  };

  useEffect(() => {
    // 1. Synchronize from local storage if available
    const local = loadLocalSession();
    if (local) {
      prevUserIdRef.current = local.user.id;
      hydrate(local.user.id);
      setSession(local);
      setLoading(false);
    }

    // 2. Listen for custom auth change event from auth.tsx
    const handleAuthChange = () => {
      const fresh = loadLocalSession();
      if (fresh) {
        prevUserIdRef.current = fresh.user.id;
        hydrate(fresh.user.id);
        setSession(fresh);
        setLoading(false);
      }
    };
    window.addEventListener("kosmo:auth_change", handleAuthChange);

    // 3. Only query Supabase client if explicitly running in Supabase mode
    const isSupabaseMode = import.meta.env.VITE_AUTH_PROVIDER === "supabase";
    if (!isSupabaseMode) {
      setLoading(false);
      return () => {
        window.removeEventListener("kosmo:auth_change", handleAuthChange);
      };
    }

    let unsubscribe: (() => void) | undefined;
    try {
      const { data: sub } = supabase.auth.onAuthStateChange((event, s) => {
        const currentUserId = s?.user?.id ?? null;
        const prevUserId = prevUserIdRef.current;

        if (event === "SIGNED_OUT") {
          if (!localStorage.getItem("kosmo_auth_session")) {
            cleanupSession();
            setSession(null);
          }
          setLoading(false);
          return;
        }

        if (prevUserId && currentUserId && prevUserId !== currentUserId) {
          cleanupSession();
        }

        if (currentUserId) {
          hydrate(currentUserId);
        }

        prevUserIdRef.current = currentUserId;
        if (s) {
          setSession(s);
        }
        setLoading(false);
      });
      unsubscribe = () => sub.subscription.unsubscribe();

      supabase.auth
        .getSession()
        .then(({ data }) => {
          if (data.session) {
            const currentUserId = data.session.user?.id ?? null;
            prevUserIdRef.current = currentUserId;
            if (currentUserId) {
              hydrate(currentUserId);
            }
            setSession(data.session);
          } else if (!loadLocalSession()) {
            cleanupSession();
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
      window.removeEventListener("kosmo:auth_change", handleAuthChange);
      if (unsubscribe) unsubscribe();
    };
  }, [queryClient]);

  const signOut = async () => {
    localStorage.removeItem("kosmo_auth_session");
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
