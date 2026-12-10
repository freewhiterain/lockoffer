// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import InterviewSetupPage from "../components/interview/InterviewSetupPage";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, pushMock, routerMock } = vi.hoisted(() => {
  const apiRequestMock = vi.fn();
  const pushMock = vi.fn();
  return { apiRequestMock, pushMock, routerMock: { push: pushMock, replace: vi.fn() } };
});

vi.mock("next/navigation", () => ({ useRouter: () => routerMock }));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

afterEach(cleanup);
beforeEach(() => {
  sessionStorage.clear();
  apiRequestMock.mockReset();
  pushMock.mockReset();
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
  apiRequestMock.mockImplementation(async (path: string) => {
    if (path === "/interviews") {
      return {
        memory_summary: { assessed_topics: 8, at_risk_topics: 2, gap_topics: 1, mastered_topics: 5 },
        issues: [],
        continue_session: { id: "session-live", status: "active" },
        recommended_topic: { topic_key: "redis.persistence", label: "Redis 持久化" },
        sessions: [
          {
            id: "session-old",
            status: "completed",
            interview_type: "tech_1",
            total_score: 78,
            verdict: "promising",
            created_at: "2026-12-07T10:00:00Z",
          },
        ],
      };
    }
    if (path === "/applications/board") {
      return {
        columns: [
          {
            id: "interview_1",
            items: [
              {
                id: "application-1",
                company: "青松科技",
                title: "后端开发工程师",
                stage: "interview_1",
              },
            ],
          },
        ],
      };
    }
    if (path === "/interviews/sessions") {
      return { session: { id: "session-new" }, turns: [], current_turn_id: null };
    }
    return {};
  });
});

describe("模拟面试准备页", () => {
  it("shows a continuation card, history, and updates the sprint preview by days", async () => {
    render(<InterviewSetupPage />);
    expect(await screen.findByRole("button", { name: /继续进行中的面试/ })).toBeInTheDocument();
    expect(screen.getByText("最近一次面试")).toBeInTheDocument();
    expect(screen.getByText("78")).toBeInTheDocument();
    fireEvent.change(screen.getByRole("spinbutton", { name: "距离面试天数" }), {
      target: { value: "2" },
    });
    expect(screen.getByText("临考冲刺模式已开启")).toBeInTheDocument();
  });

  it("starts the selected interview and navigates into the room", async () => {
    render(<InterviewSetupPage />);
    fireEvent.click(await screen.findByRole("combobox", { name: "关联投递" }));
    fireEvent.click(screen.getByRole("option", { name: "青松科技 · 后端开发工程师" }));
    fireEvent.change(screen.getByRole("spinbutton", { name: "距离面试天数" }), {
      target: { value: "2" },
    });
    fireEvent.click(screen.getByRole("button", { name: "开始模拟面试" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith(
      "/interviews/sessions",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({
          application_id: "application-1",
          interview_type: "tech_1",
          mode: "text",
          total_questions: 6,
          days_until_interview: 2,
        }),
      }),
    ));
    expect(pushMock).toHaveBeenCalledWith("/interviews/session-new");
  });
});
