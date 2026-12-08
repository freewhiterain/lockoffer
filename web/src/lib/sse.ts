import { API_BASE_URL, ApiError, type ApiEnvelope } from "./api";

export interface ApiStreamEvent {
  event: string;
  data: unknown;
}

export interface StreamApiOptions {
  accessToken: string;
  body: unknown;
  signal?: AbortSignal;
  onEvent: (event: ApiStreamEvent) => void | Promise<void>;
}

function parseFrame(frame: string): ApiStreamEvent | null {
  let event = "message";
  const data: string[] = [];
  for (const line of frame.split("\n")) {
    if (!line || line.startsWith(":")) continue;
    const separator = line.indexOf(":");
    const field = separator < 0 ? line : line.slice(0, separator);
    const value = separator < 0 ? "" : line.slice(separator + 1).replace(/^ /, "");
    if (field === "event") event = value;
    if (field === "data") data.push(value);
  }
  if (!data.length) return null;
  return { event, data: JSON.parse(data.join("\n")) as unknown };
}

async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  let envelope: ApiEnvelope<unknown> | null = null;
  try {
    envelope = (await response.json()) as ApiEnvelope<unknown>;
  } catch {
    // Non-envelope errors use the status and request ID below.
  }
  return new ApiError(envelope?.message ?? "流式请求失败，请稍后重试", {
    code: envelope?.code ?? 50001,
    requestId: envelope?.request_id ?? response.headers.get("X-Request-ID") ?? "",
    status: response.status,
    data: envelope?.data,
  });
}

export async function streamApiEvents(path: string, options: StreamApiOptions): Promise<void> {
  const { accessToken, body, onEvent, signal } = options;
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`, {
      method: "POST",
      headers: {
        Accept: "text/event-stream",
        Authorization: `Bearer ${accessToken}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(body),
      signal,
    });
  } catch (cause) {
    if (cause instanceof Error && cause.name === "AbortError") throw cause;
    throw new ApiError("无法连接 LockOffer 服务，请稍后重试", {
      code: 50301,
      requestId: "",
      status: 0,
    });
  }

  if (!response.ok) throw await apiErrorFromResponse(response);
  if (!response.headers.get("Content-Type")?.includes("text/event-stream") || !response.body) {
    throw new ApiError("服务没有返回有效的流式响应", {
      code: 50001,
      requestId: response.headers.get("X-Request-ID") ?? "",
      status: response.status,
    });
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (value) buffer += decoder.decode(value, { stream: !done });
      buffer = buffer.replace(/\r\n/g, "\n");
      let frameEnd = buffer.indexOf("\n\n");
      while (frameEnd >= 0) {
        const frame = buffer.slice(0, frameEnd);
        buffer = buffer.slice(frameEnd + 2);
        const event = parseFrame(frame);
        if (event) await onEvent(event);
        frameEnd = buffer.indexOf("\n\n");
      }
      if (done) break;
    }
    if (buffer.trim()) {
      const event = parseFrame(buffer);
      if (event) await onEvent(event);
    }
  } finally {
    reader.releaseLock();
  }
}
