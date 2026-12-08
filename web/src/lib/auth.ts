export interface AuthUser {
  id: string;
  email: string;
  name: string;
  avatar_url?: string | null;
  target_role?: string | null;
  target_level?: string;
  preferences?: Record<string, unknown>;
}

export interface AuthSession {
  access_token: string;
  refresh_token: string;
  user: AuthUser;
}

const AUTH_SESSION_KEY = "lockoffer.auth.v1";

function browserSessionStorage(): Storage | null {
  return typeof window === "undefined" ? null : window.sessionStorage;
}

export function saveAuthSession(session: AuthSession): void {
  browserSessionStorage()?.setItem(AUTH_SESSION_KEY, JSON.stringify(session));
}

export function loadAuthSession(): AuthSession | null {
  const stored = browserSessionStorage()?.getItem(AUTH_SESSION_KEY);
  if (!stored) return null;
  try {
    const value = JSON.parse(stored) as Partial<AuthSession>;
    if (
      typeof value.access_token === "string" &&
      typeof value.refresh_token === "string" &&
      value.user &&
      typeof value.user.id === "string" &&
      typeof value.user.email === "string"
    ) {
      return value as AuthSession;
    }
  } catch {
    // Invalid local state should not keep the user from signing in again.
  }
  browserSessionStorage()?.removeItem(AUTH_SESSION_KEY);
  return null;
}

export function getAccessToken(): string | null {
  return loadAuthSession()?.access_token ?? null;
}

export function clearAuthSession(): void {
  browserSessionStorage()?.removeItem(AUTH_SESSION_KEY);
}
