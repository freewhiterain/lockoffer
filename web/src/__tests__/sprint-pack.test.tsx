// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SprintPackPage from "../components/interview/SprintPackPage";
import { saveAuthSession } from "../lib/auth";
import { ApiError } from "@/lib/api";

const { apiRequestMock, routerMock, paramsMock } = vi.hoisted(() => ({
  apiRequestMock: vi.fn(),
  routerMock: { push: vi.fn(), replace: vi.fn() },
  paramsMock: { applicationId: "application-1" },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => routerMock,
  useParams: () => paramsMock,
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});
beforeEach(() => {
  sessionStorage.clear();
  apiRequestMock.mockReset();
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
  apiRequestMock.mockImplementation(async (path: string, options?: RequestInit) => {
    if (path === "/sprint/application-1" && !options?.method) {
      throw new ApiError("该投递还没有生成突击包", { code: 40401, requestId: "req-1", status: 404 });
    }
    if (path === "/sprint/application-1/generate") {
      return {
        id: "pack-1",
        application_id: "application-1",
        content: {
          application_id: "application-1",
          company: "青松科技",
          job_title: "后端开发工程师",
          generated_at: "2026-12-08T10:00:00Z",
          hours_until_interview: 18,
          top_questions: [
            {
              topic_key: "redis.persistence",
              topic_label: "Redis 持久化",
              question_text: "请结合线上项目说明 Redis 持久化方案的选择和恢复验证。",
              answer_skeleton: ["背景：明确业务限制", "行动：说明关键取舍", "验证：给出可核对的结果"],
            },
          ],
          rescue_cards: [
            {
              topic_key: "redis.persistence",
              topic_label: "Redis 持久化",
              status: "gap",
              severity: "high",
              tips: ["梳理核心概念", "结合项目说明", "用指标验证"],
            },
          ],
          resume_metrics: ["38%", "12000 QPS"],
          reverse_questions: ["团队前三个月的目标是什么？", "当前最关注的可靠性指标是什么？", "岗位会与哪些团队协作？"],
        },
        created_at: "2026-12-08T10:00:00Z",
        updated_at: "2026-12-08T10:00:00Z",
      };
    }
    return {};
  });
});

describe("48h 面试突击包", () => {
  it("generates a pack from owner data and supports print", async () => {
    const print = vi.spyOn(window, "print").mockImplementation(() => undefined);
    render(<SprintPackPage />);
    fireEvent.click(await screen.findByRole("button", { name: "生成我的 48h 突击包" }));
    expect(await screen.findByRole("heading", { name: /青松科技.*后端开发工程师/ })).toBeInTheDocument();
    expect(screen.getByText(/38%/)).toBeInTheDocument();
    expect(screen.getByText(/12000 QPS/)).toBeInTheDocument();
    expect(screen.getByText(/Redis 持久化方案的选择/)).toBeInTheDocument();
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith(
      "/sprint/application-1/generate",
      expect.objectContaining({ method: "POST", accessToken: "access-token" }),
    ));
    fireEvent.click(screen.getByRole("button", { name: "打印突击包" }));
    expect(print).toHaveBeenCalledOnce();
  });
});
