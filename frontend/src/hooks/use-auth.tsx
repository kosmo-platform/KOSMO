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
  const [session, setSession] = useState<Session | null>(null);
  const [loading, setLoading] = useState(true);
  const prevUserIdRef = useRef<string | null>(null);

  const cleanupSession = () => {
    clearUserSessionStorage();
    resetCodeGenState();
    queryClient.clear();
  };

  useEffect(() => {
    const { data: sub } = supabase.auth.onAuthStateChange((event, s) => {
      const currentUserId = s?.user?.id ?? null;
      const prevUserId = prevUserIdRef.current;

      // Si el usuario cerró sesión o cambió a otra cuenta
      if (event === "SIGNED_OUT" || (prevUserId && currentUserId && prevUserId !== currentUserId)) {
        cleanupSession();
      }

      if (currentUserId) {
        hydrate(currentUserId);
      }

      prevUserIdRef.current = currentUserId;
      setSession(s);
      setLoading(false);
    });

    supabase.auth.getSession().then(({ data }) => {
      const currentUserId = data.session?.user?.id ?? null;
      prevUserIdRef.current = currentUserId;
      if (currentUserId) {
        hydrate(currentUserId);
      } else {
        cleanupSession();
      }
      setSession(data.session);
      setLoading(false);
    });

    return () => sub.subscription.unsubscribe();
  }, [queryClient]);

  const signOut = async () => {
    cleanupSession();
    await supabase.auth.signOut();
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
