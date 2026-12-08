import { afterEach, describe, expect, it, vi } from "vitest";

import { ApiError } from "../lib/api";
import { streamApiEvents } from "../lib/sse";

afterEach(() => vi.unstubAllGlobals());

describe("SSE client", () => {
  it("parses event frames split across chunks and keeps their order", async () => {
    const encoder = new TextEncoder();
    const payload = [
      "event: delta\r\ndata: {\"content\":\"Redis AOF\"}\r\n\r\n",
      "event: citation\ndata: {\"index\":1,\"title\":\"redis.md\"}\n\n",
      "event: done\ndata: {\"message_id\":\"message-1\"}\n\n",
    ].join("");
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(encoder.encode(payload.slice(0, 29)));
        controller.enqueue(encoder.encode(payload.slice(29, 82)));
        controller.enqueue(encoder.encode(payload.slice(82)));
        controller.close();
      },
    });
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response(stream, {
        headers: { "Content-Type": "text/event-stream" },
      })),
    );
    const events: Array<{ event: string; data: unknown }> = [];

    await streamApiEvents("/chat/threads/thread-1/messages", {
      accessToken: "access-token",
      body: { content: "Redis AOF" },
      onEvent: (event) => { events.push(event); },
    });

    expect(events).toEqual([
      { event: "delta", data: { content: "Redis AOF" } },
      { event: "citation", data: { index: 1, title: "redis.md" } },
      { event: "done", data: { message_id: "message-1" } },
    ]);
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/chat/threads/thread-1/messages"),
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({ Authorization: "Bearer access-token" }),
      }),
    );
  });

  it("preserves the API envelope when an SSE request fails before streaming", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      code: 40401,
      message: "对话不存在",
      data: null,
      request_id: "req-chat",
    }), { status: 404, headers: { "Content-Type": "application/json" } })));

    await expect(streamApiEvents("/chat/threads/missing/messages", {
      accessToken: "access-token",
      body: { content: "hello" },
      onEvent: () => undefined,
    })).rejects.toMatchObject({ code: 40401, requestId: "req-chat" } satisfies Partial<ApiError>);
  });
});
