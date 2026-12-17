// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { afterEach, describe, expect, it, vi } from "vitest";
import { apiBlobRequest, apiRequest, apiStreamSse, ApiError } from "@/lib/api";
import { clearAuthSession, loadAuthSession, saveAuthSession, type AuthSession } from "@/lib/auth";
import { formatBytes, formatClock, normalizeRoleOption, topicLabel } from "@/lib/format";

const session: AuthSession = {
  access_token: "access-token",
  refresh_token: "refresh-token",
  user: { id: "u1", email: "lin@example.com", name: "林知远" },
};
const jsonResponse = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

afterEach(() => {
  clearAuthSession();
  vi.unstubAllGlobals();
});

describe("auth session storage", () => {
  it("saves, loads, and clears the session", () => {
    expect(loadAuthSession()).toBeNull();
    saveAuthSession(session);
    expect(loadAuthSession()).toEqual(session);
    clearAuthSession();
    expect(loadAuthSession()).toBeNull();
  });

  it("clears malformed stored session data and recovers", () => {
    sessionStorage.setItem("lockoffer.auth.v1", "{broken");
    expect(loadAuthSession()).toBeNull();
    expect(sessionStorage.getItem("lockoffer.auth.v1")).toBeNull();
    sessionStorage.setItem("lockoffer.auth.v1", JSON.stringify({ access_token: 7 }));
    expect(loadAuthSession()).toBeNull();
  });
});

describe("API helpers", () => {
  it("renews once for simultaneous JSON, stream and file reads without losing the profile", async () => {
    saveAuthSession(session);
    let renewals = 0;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init: RequestInit) => {
        if (url.endsWith("/auth/refresh")) {
          renewals++;
          return jsonResponse({ data: { access_token: "new", refresh_token: "next" } });
        }
        if (new Headers(init.headers).get("Authorization") !== "Bearer new")
          return jsonResponse({}, 401);
        if (url.endsWith("/stream")) return new Response("event: done\r\ndata: 1\r\n\r\n");
        return jsonResponse({ data: 42 });
      }),
    );
    const event = vi.fn();
    const [value, blob] = await Promise.all([
      apiRequest("/data"),
      apiBlobRequest("/file"),
      apiStreamSse("/stream", {}, event),
    ]);
    expect(renewals).toBe(1);
    expect(value).toBe(42);
    expect(blob.size).toBeGreaterThan(0);
    expect(event).toHaveBeenCalledWith({ event: "done", data: 1 });
    expect(loadAuthSession()).toEqual({ ...session, access_token: "new", refresh_token: "next" });
  });
  it("attaches the stored Bearer token and unwraps the data envelope", async () => {
    saveAuthSession(session);
    const fetchMock = vi.fn().mockResolvedValue(jsonResponse({ code: 0, data: { ok: true } }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(apiRequest("/thing")).resolves.toEqual({ ok: true });
    expect(fetchMock.mock.calls[0][1].headers.get("Authorization")).toBe("Bearer access-token");
  });

  it.each([400, 500])("preserves backend error details for HTTP %i", async (status) => {
    vi.stubGlobal(
      "fetch",
      vi
        .fn()
        .mockResolvedValue(
          jsonResponse({ code: 40901, message: "Conflict", data: { field: "slot" } }, status),
        ),
    );
    try {
      await apiRequest("/thing");
      throw new Error("Expected apiRequest to reject");
    } catch (error) {
      expect(error).toBeInstanceOf(ApiError);
      expect(error).toMatchObject({ message: "Conflict", status, code: 40901, data: { field: "slot" } });
    }
  });

  it("parses multiple SSE event types", async () => {
    saveAuthSession(session);
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(
          new TextEncoder().encode(
            'event: delta\ndata: {"text":"Hello"}\n\nevent: citation\ndata: {"id":"d1"}\n\nevent: done\ndata: {"thread_id":"t1"}\n\n',
          ),
        );
        controller.close();
      },
    });
    const fetchMock = vi.fn().mockResolvedValue(new Response(stream, { status: 200 }));
    vi.stubGlobal("fetch", fetchMock);
    const events: Array<{ event: string; data: unknown }> = [];
    await apiStreamSse("/chat/stream", { content: "Hi" }, (event) => events.push(event));
    expect(events).toEqual([
      { event: "delta", data: { text: "Hello" } },
      { event: "citation", data: { id: "d1" } },
      { event: "done", data: { thread_id: "t1" } },
    ]);
    expect(new Headers(fetchMock.mock.calls[0][1].headers).get("Authorization")).toBe(
      "Bearer access-token",
    );
  });
});

describe("format helpers", () => {
  it("normalizes a Chinese role label and formats topics, bytes, and clock time", () => {
    expect(normalizeRoleOption("后端研发工程师")).toBe("backend");
    expect(topicLabel("redis.distributed_lock")).toContain("Redis");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1.5 KB");
    expect(formatClock(125)).toBe("02:05");
  });
});
