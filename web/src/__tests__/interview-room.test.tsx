// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import InterviewRoomPage from "../components/interview/InterviewRoomPage";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, routerMock, paramsMock } = vi.hoisted(() => ({
  apiRequestMock: vi.fn(),
  routerMock: { push: vi.fn(), replace: vi.fn() },
  paramsMock: { sessionId: "session-1" },
}));

vi.mock("next/navigation", () => ({
  useRouter: () => routerMock,
  useParams: () => paramsMock,
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

const activeSession = {
  session: {
    id: "session-1",
    application_id: "application-1",
    interview_type: "tech_1",
    days_until_interview: 2,
    status: "active",
    total_score: null,
    verdict: null,
    report: null,
    blueprint: { mode: "voice" },
  },
  turns: [
    {
      id: "turn-1",
      turn_index: 1,
      quota_type: "memory",
      topic_key: "redis.persistence",
      difficulty_level: 2,
      question_text: "请结合项目说明 Redis 持久化策略的选择、恢复边界与延迟取舍。",
      followups: [],
      answer_text: null,
      score: null,
      evaluation: null,
      retry_question_text: null,
      retry_answer_text: null,
      retry_score: null,
      retry_diff_summary: null,
      status: "active",
    },
    {
      id: "turn-2",
      turn_index: 2,
      quota_type: "jd",
      topic_key: "redis.replication",
      difficulty_level: 2,
      question_text: "当 Redis 副本延迟持续升高时，你会如何判断风险并保护业务读路径？",
      followups: [],
      answer_text: null,
      score: null,
      evaluation: null,
      retry_question_text: null,
      retry_answer_text: null,
      retry_score: null,
      retry_diff_summary: null,
      status: "active",
    },
  ],
  current_turn_id: "turn-1",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});
beforeEach(() => {
  sessionStorage.clear();
  apiRequestMock.mockReset();
  routerMock.push.mockReset();
  paramsMock.sessionId = "session-1";
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
  apiRequestMock.mockImplementation(async (path: string) => {
    if (path === "/interviews/sessions/session-1") return activeSession;
    if (path.endsWith("/skip")) return { current_turn_id: "turn-2" };
    if (path.endsWith("/finish")) {
      return { report: { total_score: 76, verdict: "steady", summary: "练习完成。", weak_topics: [] } };
    }
    return {};
  });
});

describe("沉浸模拟面试间", () => {
  it("submits an answer through SSE and advances the active question", async () => {
    const nextSession = {
      ...activeSession,
      current_turn_id: "turn-2",
      turns: [
        { ...activeSession.turns[0], answer_text: "已回答项目问题。", score: 68, status: "completed" },
        activeSession.turns[1],
      ],
    };
    let loaded = 0;
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/interviews/sessions/session-1") return loaded++ === 0 ? activeSession : nextSession;
      return {};
    });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response(
      "event: turn_complete\ndata: {\"turn_id\":\"turn-1\",\"score\":68}\n\nevent: done\ndata: {\"current_turn_id\":\"turn-2\"}\n\n",
      { status: 200, headers: { "Content-Type": "text/event-stream" } },
    )));
    render(<InterviewRoomPage />);
    expect(await screen.findByText(/Redis 持久化策略/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "你的回答" }), {
      target: { value: "在交易缓存项目中，我根据数据窗口选 AOF everysec，再用故障演练验证恢复时间和 P99 延迟。" },
    });
    fireEvent.click(screen.getByRole("button", { name: "提交回答" }));
    expect(await screen.findByText(/Redis 副本延迟持续升高/)).toBeInTheDocument();
    expect(fetch).toHaveBeenCalledWith(
      expect.stringContaining("/interviews/sessions/session-1/turns/turn-1/answer"),
      expect.objectContaining({ method: "POST" }),
    );
  });

  it("can skip, finish, and toggle spoken question playback", async () => {
    const nextSession = {
      ...activeSession,
      current_turn_id: "turn-2",
      turns: [
        { ...activeSession.turns[0], score: 0, evaluation: { skipped: true }, status: "completed" },
        activeSession.turns[1],
      ],
    };
    let skipped = false;
    const speech = { cancel: vi.fn(), speak: vi.fn() };
    vi.stubGlobal("SpeechSynthesisUtterance", class { text: string; constructor(text: string) { this.text = text; } });
    Object.defineProperty(window, "speechSynthesis", { configurable: true, value: speech });
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/interviews/sessions/session-1") return skipped ? nextSession : activeSession;
      if (path.endsWith("/skip")) { skipped = true; return { current_turn_id: "turn-2" }; }
      if (path.endsWith("/finish")) {
        return { report: { total_score: 76, verdict: "steady", summary: "练习完成。", weak_topics: [] } };
      }
      return {};
    });
    render(<InterviewRoomPage />);
    expect(await screen.findByText(/Redis 持久化策略/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "朗读当前问题" }));
    expect(speech.speak).toHaveBeenCalledOnce();
    fireEvent.click(screen.getByRole("button", { name: "跳过本题" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith(
      "/interviews/sessions/session-1/turns/turn-1/skip",
      expect.objectContaining({ method: "POST" }),
    ));
    expect(await screen.findByText(/Redis 副本延迟持续升高/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "结束并生成报告" }));
    expect(await screen.findByText("76")).toBeInTheDocument();
  });

  it("starts a low-score retry and renders the persisted comparison", async () => {
    const completed = {
      ...activeSession,
      session: {
        ...activeSession.session,
        status: "completed",
        total_score: 66,
        verdict: "needs_focus",
        report: { total_score: 66, summary: "练习完成。", weak_topics: [] },
      },
      current_turn_id: null,
      turns: [
        {
          ...activeSession.turns[0],
          answer_text: "我会开启 AOF。",
          score: 52,
          evaluation: { score: 52, improvements: ["补充线上验证数据"] },
          status: "completed",
        },
        { ...activeSession.turns[1], answer_text: "完成项目验证。", score: 80, status: "completed" },
      ],
    };
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/interviews/sessions/session-1") return completed;
      if (path.endsWith("/retry/start")) return { retry_question_text: "换一种线上故障场景，如何选择 Redis AOF 策略并验证恢复边界？" };
      if (path.endsWith("/retry/submit")) {
        return {
          comparison: {
            turn_id: "turn-1",
            topic_key: "redis.persistence",
            initial_score: 52,
            retry_score: 84,
            delta: 32,
            initial_answer: "我会开启 AOF。",
            retry_answer: "用 AOF everysec，并通过故障演练验证恢复时间和延迟。",
            diff_summary: "重答提升 32 分，补充了线上验证证据。",
            initial_evaluation: { improvements: ["补充线上验证数据"] },
            retry_evaluation: { strengths: ["给出了可验证的线上证据"] },
          },
        };
      }
      return {};
    });
    render(<InterviewRoomPage />);
    expect(await screen.findByRole("region", { name: "本场复盘报告" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "开始二刷：redis.persistence" }));
    expect(await screen.findByText(/换一种线上故障场景/)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "二刷回答 redis.persistence" }), {
      target: { value: "使用 AOF everysec，并安排故障演练验证恢复时间和 P99 延迟。" },
    });
    fireEvent.click(screen.getByRole("button", { name: "提交二刷回答" }));
    expect(await screen.findByText("52 → 84 (+32)")).toBeInTheDocument();
    expect(apiRequestMock).toHaveBeenCalledWith(
      "/interviews/turns/turn-1/retry/submit",
      expect.objectContaining({ method: "POST" }),
    );
  });
});
