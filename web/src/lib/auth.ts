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

function getStorage(): Storage | null {
  return typeof window === "undefined" ? null : window.sessionStorage;
}

export function saveAuthSession(session: AuthSession): void {
  getStorage()?.setItem(AUTH_SESSION_KEY, JSON.stringify(session));
}

export function loadAuthSession(): AuthSession | null {
  const raw = getStorage()?.getItem(AUTH_SESSION_KEY);
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<AuthSession>;
    if (
      typeof parsed.access_token === "string" &&
      typeof parsed.refresh_token === "string" &&
      parsed.user &&
      typeof parsed.user.id === "string" &&
      typeof parsed.user.email === "string"
    ) {
      return parsed as AuthSession;
    }
  } catch {
    // Corrupted session payload; clear below.
  }
  getStorage()?.removeItem(AUTH_SESSION_KEY);
  return null;
}

export function getAccessToken(): string | null {
  return loadAuthSession()?.access_token ?? null;
}

export function clearAuthSession(): void {
  getStorage()?.removeItem(AUTH_SESSION_KEY);
}
