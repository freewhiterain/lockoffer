import { afterEach, describe, expect, it, vi } from "vitest";

import { apiRequest, ApiError } from "../lib/api";

afterEach(() => vi.unstubAllGlobals());

describe("API error details", () => {
  it("preserves structured conflict data from the response envelope", async () => {
    const event = { id: "event-1", title: "青松科技一面", start_at: "2026-12-10T14:00:00+08:00", end_at: "2026-12-10T15:00:00+08:00" };
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(JSON.stringify({
      code: 40901,
      message: "面试日程时间冲突",
      data: { conflicting_event: event },
      request_id: "req-conflict",
    }), { status: 409, headers: { "Content-Type": "application/json" } })));

    await expect(apiRequest("/schedules", { method: "POST" })).rejects.toMatchObject({
      code: 40901,
      data: { conflicting_event: event },
    } satisfies Partial<ApiError>);
  });
});
