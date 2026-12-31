import { verify } from "./verification";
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

const renewals = new Map<string, Promise<string | null>>();

async function renew(previous: AuthSession): Promise<string | null> {
  const response = await fetch(apiBaseUrl() + "/auth/refresh", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ refresh_token: previous.refresh_token }),
  });
  const payload = await response.json();
  const current = loadAuthSession();
  if (!current || current.refresh_token !== previous.refresh_token) return null;
  if (!response.ok) {
    if (response.status === 401) {
      clearAuthSession();
      window.dispatchEvent(new Event("lockoffer:expired"));
    }
    throw new ApiError(payload.message || "登录续期失败，请重试", response.status);
  }
  const { access_token, refresh_token } = payload.data ?? {};
  if (!access_token || !refresh_token) throw new ApiError("登录续期失败", 502);
  saveAuthSession({ ...current, access_token, refresh_token });
  return access_token;
}

function freshToken(previous: AuthSession) {
  const current = loadAuthSession();
  if (!current || current.user.id !== previous.user.id) return null;
  if (current.access_token !== previous.access_token) return current.access_token;
  const key = previous.refresh_token;
  const pending = renewals.get(key) ?? renew(previous).finally(() => renewals.delete(key));
  renewals.set(key, pending);
  return pending;
}

async function send(path: string, options: RequestOptions): Promise<Response> {
  const { accessToken, skipAuthRefresh, headers: custom, ...init } = options;
  const session = loadAuthSession();
  const headers = new Headers(custom);
  if (init.body != null && !(init.body instanceof FormData) && !headers.has("Content-Type"))
    headers.set("Content-Type", "application/json");
  const url = apiBaseUrl() + (path.startsWith("/") ? path : "/" + path);
  const attempt = (token?: string) => {
    if (token) headers.set("Authorization", "Bearer " + token);
    return fetch(url, { ...init, headers: new Headers(headers) });
  };
  let response = await attempt(accessToken ?? session?.access_token);
  if (response.status === 428 && ["/auth/register", "/auth/login"].includes(path)) {
    const email = path === "/auth/register" ? JSON.parse(String(init.body)).email : undefined;
    const extra = await verify(apiBaseUrl(), email);
    for (const [key, value] of Object.entries(extra)) headers.set(key, value);
    response = await attempt(accessToken ?? session?.access_token);
  }
  if (
    response.status === 401 &&
    session &&
    !accessToken &&
    !skipAuthRefresh &&
    !["/auth/login", "/auth/register", "/auth/demo-login", "/auth/refresh"].includes(path)
  ) {
    const token = await freshToken(session);
    if (token) response = await attempt(token);
  }
  if (!response.ok) {
    const err = await response.json().catch(() => ({}));
    throw new ApiError(
      err?.message || err?.detail || "请求失败 (" + response.status + ")",
      response.status,
      err?.code,
      err?.data,
    );
  }
  return response;
}

export async function apiRequest<T = unknown>(path: string, options: RequestOptions = {}): Promise<T> {
  const response = await send(path, options);
  if (response.status === 204) return undefined as T;
  const payload = await response.json();
  return payload && typeof payload === "object" && "data" in payload ? payload.data : payload;
}

export async function apiBlobRequest(path: string, options: RequestOptions = {}) {
  return (await send(path, options)).blob();
}

export type InterviewPromptTarget = { sessionId: string; turnId: string; step: number };

export function apiStreamRequest(path: string, options: RequestOptions = {}) {
  return send(path, options);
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
) {
  const response = await send(path, {
    ...options,
    method: "POST",
    headers: { Accept: "text/event-stream" },
    body: JSON.stringify(body),
  });
  if (!response.body) throw new ApiError("没有收到回复，请重试", 502);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { done, value } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() ?? "";
      blocks.forEach((block) => parseSseChunk(block, onEvent));
      if (done) break;
    }
    if (buffer.trim()) parseSseChunk(buffer, onEvent);
  } finally {
    await reader.cancel().catch(() => {});
    reader.releaseLock();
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
  let data: unknown = rawData;
  try {
    data = JSON.parse(rawData);
  } catch {
    /* An SSE event can carry plain text. */
  }
  onEvent({ event: eventName, data });
}
