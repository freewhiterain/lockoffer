// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import InterviewReportPage from "../components/review/InterviewReportPage";
import type { InterviewSessionReportResponse } from "../lib/reviews";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, pushMock, routerMock } = vi.hoisted(() => {
  const apiRequestMock = vi.fn();
  const pushMock = vi.fn();
  return { apiRequestMock, pushMock, routerMock: { push: pushMock, replace: vi.fn() } };
});

const echartsMock = vi.hoisted(() => ({
  init: vi.fn((element: HTMLElement) => ({
    setOption: vi.fn(),
    resize: vi.fn(),
    dispose: vi.fn(),
    element,
  })),
}));

vi.mock("next/navigation", () => ({ useRouter: () => routerMock }));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});
vi.mock("echarts", () => ({ init: echartsMock.init }));

const fixture: InterviewSessionReportResponse = {
  session: {
    id: "session-1",
    session_kind: "real_audio_review",
    interview_type: "real_audio",
    status: "completed",
    application_id: "application-1",
    job_id: null,
    resume_id: null,
    total_score: 74,
    verdict: "borderline",
    created_at: "2026-12-07T10:00:00Z",
    completed_at: "2026-12-08T10:00:00Z",
  },
  source_reliability: 1,
  report: {
    overall_score: 74,
    previous_score: 69,
    verdict: "borderline",
    verdict_label: "基础扎实，补齐表达细节后会更有说服力",
    speech_stats: { duration_min: 32, words_per_min: 148, followup_count: 2 },
    topic_radar: [
      { turn_index: 1, topic_key: "redis.persistence", topic_label: "Redis 持久化", score: 82, target_score: 65, passed: true },
      { turn_index: 2, topic_key: "mysql.index", topic_label: "MySQL 索引", score: 54, target_score: 65, passed: false },
    ],
    general_abilities: {
      dimensions: ["知识准确", "表达结构", "项目 ownership", "问题拆解", "方案权衡", "岗位匹配"],
      current: [82, 74, 69, 78, 64, 72],
      historical_avg: [70, 68, 61, 66, 63, 70],
    },
    mastery_trend: [{ date: "12-01", score: 65 }, { date: "12-08", score: 74 }],
    memory_updates: [{ topic_key: "redis.persistence", topic_label: "Redis 持久化", before: "掌握", after: "熟练", delta_text: "回答体现了稳定掌握。" }],
    turns: [
      {
        turn_index: 1,
        topic_key: "redis.persistence",
        topic_label: "Redis 持久化",
        score: 82,
        question_text: "Redis 如何持久化数据？",
        followups: ["AOF 重写会怎样影响性能？"],
        answer_text: "我会结合业务场景选择 RDB 或 AOF。",
        quote: "结合业务场景选择 RDB 或 AOF",
        quote_verified: true,
        strengths: ["区分了两种持久化方式"],
        blindspots: [],
        reference_answer: "可以从恢复速度、文件体积和数据丢失窗口对比。",
        used_fallback: false,
      },
      {
        turn_index: 2,
        topic_key: "mysql.index",
        topic_label: "MySQL 索引",
        score: 54,
        question_text: "什么情况下索引会失效？",
        followups: [],
        answer_text: "我不太确定。",
        quote: null,
        quote_verified: false,
        strengths: [],
        blindspots: ["需要补充常见索引失效场景"],
        reference_answer: "可从隐式转换、函数操作和最左前缀原则展开。",
        used_fallback: true,
      },
    ],
  },
  post_checklist: null,
};

afterEach(cleanup);
beforeEach(() => {
  sessionStorage.clear();
  apiRequestMock.mockReset();
  pushMock.mockReset();
  echartsMock.init.mockClear();
  saveAuthSession({ access_token: "access-token", refresh_token: "refresh-token", user: { id: "user-1", email: "lin@example.com", name: "林知远" } });
  apiRequestMock.mockImplementation(async (path: string) => path === "/applications/board"
    ? { columns: [{ items: [{ id: "application-1", company: "青松科技", title: "后端工程师", stage: "interview_2" }] }] }
    : fixture);
});

describe("共享面试复盘报告", () => {
  it("shows score, source, speech stats, charts, trend, and expandable weak-turn detail", async () => {
    render(<InterviewReportPage sessionId="session-1" />);
    expect(await screen.findByRole("heading", { name: "本场面试复盘" })).toBeInTheDocument();
    expect(screen.getByLabelText("本场总分 74 分")).toBeInTheDocument();
    expect(screen.getByText("+5 分")).toBeInTheDocument();
    expect(screen.getByText("真实面试 · 权重 1.0")).toBeInTheDocument();
    expect(await screen.findByText(/青松科技/)).toBeInTheDocument();
    expect(screen.getByText("148 字/分")).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "考察点目标雷达" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "逐题得分与历史趋势" })).toBeInTheDocument();
    expect(screen.getByRole("img", { name: "通用能力六维对比" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "趋势" }));
    expect(screen.getByText("近期面试掌握度趋势")).toBeInTheDocument();

    expect(screen.getByText("Redis 如何持久化数据？")).toBeInTheDocument();
    fireEvent.click(screen.getByText("Redis 如何持久化数据？"));
    expect(screen.getByText("原话证据 · 已核验")).toBeInTheDocument();
    expect(screen.getByText("“结合业务场景选择 RDB 或 AOF”")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /仅看未达标/ }));
    expect(screen.queryByText("Redis 如何持久化数据？")).not.toBeInTheDocument();
    const weakQuestion = screen.getByText("什么情况下索引会失效？");
    fireEvent.click(weakQuestion);
    const weakTurn = weakQuestion.closest("details");
    expect(weakTurn).not.toBeNull();
    expect(within(weakTurn as HTMLElement).getByText("MySQL 索引")).toBeInTheDocument();
    expect(within(weakTurn as HTMLElement).getByText("我不太确定。")).toBeInTheDocument();
    expect(within(weakTurn as HTMLElement).getByText("可从隐式转换、函数操作和最左前缀原则展开。")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /打开二刷练习/ })).toHaveAttribute("href", "/interviews/session-1");
  });

  it("saves the real-interview checklist and restores it after the report is reloaded", async () => {
    let savedChecklist: InterviewSessionReportResponse["post_checklist"] = null;
    apiRequestMock.mockImplementation(async (path: string, options?: RequestInit & { accessToken?: string }) => {
      if (path.endsWith("/post-checklist")) {
        savedChecklist = { asked_topics: ["redis.persistence"], notes: "追问了持久化恢复流程", updated_at: "2026-12-08T12:00:00Z" };
        return { ...savedChecklist, memory_job_id: "memory-job-1" };
      }
      return { ...fixture, post_checklist: savedChecklist };
    });
    const view = render(<InterviewReportPage sessionId="session-1" />);
    expect(await screen.findByRole("heading", { name: "面后考点确认" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("checkbox", { name: "Redis 持久化" }));
    fireEvent.change(screen.getByRole("textbox", { name: "补充面后复盘" }), { target: { value: "追问了持久化恢复流程" } });
    fireEvent.click(screen.getByRole("button", { name: "保存面后考点" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith(
      "/interviews/sessions/session-1/post-checklist",
      expect.objectContaining({
        method: "POST",
        accessToken: "access-token",
        body: JSON.stringify({ asked_topics: ["redis.persistence"], notes: "追问了持久化恢复流程" }),
      }),
    ));
    expect(await screen.findByText("面后考点已保存，记忆正在校准。")).toBeInTheDocument();
    view.unmount();

    render(<InterviewReportPage sessionId="session-1" />);
    expect(await screen.findByRole("checkbox", { name: "Redis 持久化" })).toBeChecked();
    expect(screen.getByRole("textbox", { name: "补充面后复盘" })).toHaveValue("追问了持久化恢复流程");
  });
});
