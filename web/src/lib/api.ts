import { clearAuthSession, loadAuthSession, saveAuthSession, type AuthSession } from "./auth";

export class ApiError extends Error {
  status: number;
  code: number;
  data?: unknown;

  constructor(message: string, status: number, code = status, data?: unknown) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.data = data;
  }
}

export function apiBaseUrl(): string {
  const raw = process.env.NEXT_PUBLIC_API_BASE_URL || "/api/v1";
  return raw.replace(/\/+$/, "");
}

interface RequestOptions extends RequestInit {
  accessToken?: string;
  skipAuthRefresh?: boolean;
}

let refreshPromise: Promise<string | null> | null = null;

async function refreshAccessToken(): Promise<string | null> {
  if (refreshPromise) return refreshPromise;
  const session = loadAuthSession();
  if (!session?.refresh_token) return null;

  refreshPromise = (async () => {
    try {
      const response = await fetch(`${apiBaseUrl()}/auth/refresh`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ refresh_token: session.refresh_token }),
      });
      if (!response.ok) {
        clearAuthSession();
        return null;
      }
      const payload = (await response.json()) as { data?: AuthSession };
      if (payload.data?.access_token) {
        saveAuthSession(payload.data);
        return payload.data.access_token;
      }
      clearAuthSession();
      return null;
    } catch {
      return null;
    } finally {
      refreshPromise = null;
    }
  })();

  return refreshPromise;
}

export async function apiRequest<T = unknown>(
  path: string,
  options: RequestOptions = {},
): Promise<T> {
  const { accessToken, skipAuthRefresh, headers: customHeaders, body, ...rest } = options;
  const token = accessToken ?? loadAuthSession()?.access_token ?? undefined;
  const isFormData = typeof FormData !== "undefined" && body instanceof FormData;

  const headers = new Headers(customHeaders);
  if (!isFormData && body !== undefined && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const url = `${apiBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
  const response = await fetch(url, { ...rest, headers, body });

  if (response.status === 401 && !skipAuthRefresh && !path.startsWith("/auth/")) {
    const nextToken = await refreshAccessToken();
    if (nextToken) {
      return apiRequest<T>(path, {
        ...options,
        accessToken: nextToken,
        skipAuthRefresh: true,
      });
    }
  }

  const text = await response.text();
  let parsed: { code?: number; message?: string; data?: T; detail?: string } = {};
  if (text) {
    try {
      parsed = JSON.parse(text) as typeof parsed;
    } catch {
      if (!response.ok) {
        throw new ApiError(text.slice(0, 180) || "请求失败", response.status);
      }
    }
  }

  if (!response.ok) {
    throw new ApiError(
      parsed.message || parsed.detail || `请求失败 (${response.status})`,
      response.status,
      parsed.code ?? response.status,
      parsed.data,
    );
  }

  return (parsed.data !== undefined ? parsed.data : parsed) as T;
}

export async function apiBlobRequest(
  path: string,
  options: RequestOptions = {},
): Promise<Blob> {
  const { accessToken, headers: customHeaders, body, ...rest } = options;
  const token = accessToken ?? loadAuthSession()?.access_token ?? undefined;
  const headers = new Headers(customHeaders);
  if (body !== undefined && !(body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const url = `${apiBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
  const response = await fetch(url, { ...rest, headers, body });
  if (!response.ok) {
    let message = `请求失败 (${response.status})`;
    try {
      const payload = (await response.json()) as { message?: string; detail?: string };
      message = payload.message || payload.detail || message;
    } catch {
      // Ignore non-JSON error body.
    }
    throw new ApiError(message, response.status);
  }
  return response.blob();
}

export interface SseEvent {
  event: string;
  data: unknown;
}

export async function apiStreamSse(
  path: string,
  body: unknown,
  onEvent: (event: SseEvent) => void,
  options: { accessToken?: string; signal?: AbortSignal } = {},
): Promise<void> {
  const token = options.accessToken ?? loadAuthSession()?.access_token ?? undefined;
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  const url = `${apiBaseUrl()}${path.startsWith("/") ? path : `/${path}`}`;
  const response = await fetch(url, {
    method: "POST",
    headers,
    body: JSON.stringify(body),
    signal: options.signal,
  });

  if (!response.ok) {
    let message = `流式请求失败 (${response.status})`;
    try {
      const err = (await response.json()) as { message?: string; detail?: string };
      message = err.message || err.detail || message;
    } catch {
      // Ignore parse error.
    }
    throw new ApiError(message, response.status);
  }

  if (!response.body) {
    const fullText = await response.text();
    parseSseChunk(fullText, onEvent);
    return;
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const parts = buffer.split("\n\n");
    buffer = parts.pop() ?? "";
    for (const part of parts) {
      parseSseChunk(part, onEvent);
    }
  }
  if (buffer.trim()) {
    parseSseChunk(buffer, onEvent);
  }
}

function parseSseChunk(block: string, onEvent: (event: SseEvent) => void): void {
  const trimmed = block.trim();
  if (!trimmed) return;
  let eventName = "message";
  const dataLines: string[] = [];
  for (const line of trimmed.split(/\r?\n/)) {
    if (line.startsWith("event:")) {
      eventName = line.slice(6).trim();
    } else if (line.startsWith("data:")) {
      dataLines.push(line.slice(5).trim());
    }
  }
  if (!dataLines.length) return;
  const rawData = dataLines.join("\n");
  try {
    onEvent({ event: eventName, data: JSON.parse(rawData) });
  } catch {
    onEvent({ event: eventName, data: rawData });
  }
}
