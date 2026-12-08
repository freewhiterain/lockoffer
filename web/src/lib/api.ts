export interface ApiEnvelope<T> {
  code: number;
  message: string;
  data: T | null;
  request_id: string;
}

export const API_BASE_URL = (
  process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000/api/v1"
).replace(/\/$/, "");

export class ApiError extends Error {
  readonly code: number;
  readonly requestId: string;
  readonly status: number;
  readonly data: unknown;

  constructor(message: string, options: { code: number; requestId: string; status: number; data?: unknown }) {
    super(message);
    this.name = "ApiError";
    this.code = options.code;
    this.requestId = options.requestId;
    this.status = options.status;
    this.data = options.data ?? null;
  }
}

export type ApiRequestOptions = RequestInit & {
  accessToken?: string;
};

export async function apiRequest<T>(path: string, options: ApiRequestOptions = {}): Promise<T> {
  const { accessToken, headers: sourceHeaders, ...requestOptions } = options;
  const headers = new Headers(sourceHeaders);
  if (typeof requestOptions.body === "string" && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  if (accessToken) headers.set("Authorization", `Bearer ${accessToken}`);

  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`, {
      ...requestOptions,
      headers,
    });
  } catch {
    throw new ApiError("无法连接 LockOffer 服务，请稍后重试", {
      code: 50301,
      requestId: "",
      status: 0,
    });
  }

  let envelope: ApiEnvelope<T>;
  try {
    envelope = (await response.json()) as ApiEnvelope<T>;
  } catch {
    throw new ApiError("服务返回了无法识别的响应", {
      code: 50001,
      requestId: response.headers.get("X-Request-ID") ?? "",
      status: response.status,
    });
  }

  if (!response.ok || envelope.code !== 0 || envelope.data === null) {
    throw new ApiError(envelope.message || "请求失败", {
      code: envelope.code,
      requestId: envelope.request_id ?? response.headers.get("X-Request-ID") ?? "",
      status: response.status,
      data: envelope.data,
    });
  }
  return envelope.data;
}

export async function apiDownload(path: string, accessToken: string, fallbackName: string): Promise<void> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE_URL}${path.startsWith("/") ? path : `/${path}`}`, {
      method: "POST",
      headers: { Authorization: `Bearer ${accessToken}` },
    });
  } catch {
    throw new ApiError("无法连接 LockOffer 服务，请稍后重试", { code: 50301, requestId: "", status: 0 });
  }
  if (!response.ok) {
    let envelope: ApiEnvelope<unknown> | null = null;
    try { envelope = (await response.json()) as ApiEnvelope<unknown>; } catch { /* use generic error */ }
    throw new ApiError(envelope?.message ?? "PDF 导出失败，请稍后重试", {
      code: envelope?.code ?? 50001,
      requestId: envelope?.request_id ?? response.headers.get("X-Request-ID") ?? "",
      status: response.status,
    });
  }

  const blob = await response.blob();
  if (blob.type !== "application/pdf" || blob.size === 0) {
    throw new ApiError("服务没有返回有效的 PDF 文件", {
      code: 50001,
      requestId: response.headers.get("X-Request-ID") ?? "",
      status: response.status,
    });
  }
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const encodedName = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const filename = encodedName ? decodeURIComponent(encodedName) : fallbackName;
  const objectUrl = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = objectUrl;
  anchor.download = filename;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}
