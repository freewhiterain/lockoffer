// @vitest-environment jsdom
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import { ApiError, API_BASE_URL, apiRequest } from "../lib/api";
import {
  clearAuthSession,
  getAccessToken,
  loadAuthSession,
  saveAuthSession,
} from "../lib/auth";

const server = setupServer();

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  sessionStorage.clear();
});
afterAll(() => server.close());

describe("web API client", () => {
  it("returns data from a successful response envelope", async () => {
    server.use(
      http.post(`${API_BASE_URL}/auth/login`, () =>
        HttpResponse.json({
          code: 0,
          message: "ok",
          request_id: "req_test_01",
          data: { access_token: "access-123", refresh_token: "refresh-123" },
        }),
      ),
    );

    const data = await apiRequest<{ access_token: string }>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email: "a@example.com", password: "secret123" }),
    });

    expect(data.access_token).toBe("access-123");
  });

  it("surfaces backend business errors without losing the request id", async () => {
    server.use(
      http.post(`${API_BASE_URL}/auth/login`, () =>
        HttpResponse.json(
          {
            code: 40101,
            message: "邮箱或密码错误",
            request_id: "req_auth_fail",
            data: null,
          },
          { status: 401 },
        ),
      ),
    );

    await expect(apiRequest("/auth/login", { method: "POST" })).rejects.toMatchObject({
      name: "ApiError",
      code: 40101,
      requestId: "req_auth_fail",
      message: "邮箱或密码错误",
    });
  });

  it("lets fetch set the multipart boundary for FormData uploads", async () => {
    let contentType: string | null = null;
    let authorization: string | null = null;
    server.use(
      http.post(`${API_BASE_URL}/resumes/import`, ({ request }) => {
        contentType = request.headers.get("content-type");
        authorization = request.headers.get("authorization");
        return HttpResponse.json({
          code: 0,
          message: "ok",
          request_id: "req_import",
          data: { resume_id: "resume-1" },
        });
      }),
    );

    const form = new FormData();
    form.append("file", new File(["resume"], "resume.txt", { type: "text/plain" }));
    await apiRequest<{ resume_id: string }>("/resumes/import", {
      method: "POST",
      accessToken: "access-token",
      body: form,
    });

    expect(contentType).toMatch(/^multipart\/form-data; boundary=/);
    expect(authorization).toBe("Bearer access-token");
  });

  it("sets JSON content type for serialized request bodies", async () => {
    let contentType: string | null = null;
    server.use(
      http.post(`${API_BASE_URL}/example`, ({ request }) => {
        contentType = request.headers.get("content-type");
        return HttpResponse.json({ code: 0, message: "ok", request_id: "req_json", data: { ok: true } });
      }),
    );

    await apiRequest<{ ok: boolean }>("/example", {
      method: "POST",
      body: JSON.stringify({ value: 1 }),
    });

    expect(contentType).toBe("application/json");
  });
});

describe("auth session storage", () => {
  it("stores and clears access/refresh credentials for the current browser session", () => {
    const session = {
      access_token: "access-token",
      refresh_token: "refresh-token",
      user: { id: "user-1", email: "a@example.com", name: "Lin" },
    };

    saveAuthSession(session);

    expect(loadAuthSession()).toEqual(session);
    expect(getAccessToken()).toBe("access-token");
    clearAuthSession();
    expect(loadAuthSession()).toBeNull();
    expect(getAccessToken()).toBeNull();
  });
});
