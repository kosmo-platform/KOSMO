export interface UserMetadata {
  display_name?: string;
  [key: string]: unknown;
}

export interface User {
  id: string;
  email?: string;
  user_metadata?: UserMetadata;
  role?: string;
  created_at?: string;
}

export interface Session {
  access_token: string;
  refresh_token?: string;
  expires_in?: number;
  expires_at?: number;
  user: User;
}

export const AUTH_SESSION_KEY = "kosmo_auth_session";
export const AUTH_CHANGE_EVENT = "kosmo:auth_change";

export function readAuthSession(): Session | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = localStorage.getItem(AUTH_SESSION_KEY);
    const session = raw ? JSON.parse(raw) : null;
    return session?.access_token && session?.user?.id ? (session as Session) : null;
  } catch {
    return null;
  }
}

export function saveAuthSession(session: Session | null): void {
  if (typeof window === "undefined") return;
  if (session) localStorage.setItem(AUTH_SESSION_KEY, JSON.stringify(session));
  else localStorage.removeItem(AUTH_SESSION_KEY);
  window.dispatchEvent(new Event(AUTH_CHANGE_EVENT));
}
