// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SettingsPage from "../app/(workspace)/settings/page";
import InterviewRoomPage from "../components/interview/InterviewRoomPage";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, routerMock, paramsMock } = vi.hoisted(() => ({
  apiRequestMock: vi.fn(),
  routerMock: { push: vi.fn(), replace: vi.fn() },
  paramsMock: { sessionId: "session-1" },
}));

vi.mock("next/navigation", () => ({ useRouter: () => routerMock, useParams: () => paramsMock }));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

const activeSession = {
  session: {
    id: "session-1", application_id: "application-1", interview_type: "tech_1",
    days_until_interview: 2, status: "active", total_score: null, verdict: null,
    report: null, blueprint: { mode: "text" },
  },
  turns: [{
    id: "turn-1", turn_index: 1, quota_type: "memory", topic_key: "redis.persistence",
    difficulty_level: 2, question_text: "请解释 Redis 的持久化策略。", followups: [],
    answer_text: null, score: null, evaluation: null, retry_question_text: null,
    retry_answer_text: null, retry_score: null, retry_diff_summary: null, status: "active",
  }],
  current_turn_id: "turn-1",
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

beforeEach(() => {
  sessionStorage.clear();
  apiRequestMock.mockReset();
  routerMock.push.mockReset();
  routerMock.replace.mockReset();
  saveAuthSession({
    access_token: "access-token", refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
  apiRequestMock.mockImplementation(async (path: string) => {
    if (path === "/auth/me") return { id: "user-1", email: "lin@example.com", name: "林知远", target_role: "backend", target_level: "campus" };
    if (path === "/settings/ai-status") return { llm_provider: "mock", llm_host: "系统配置", llm_model_fast: "mock-fast", llm_model_strong: "mock-strong", llm_api_key_configured: false, speech_provider: "mock", embedding_model: "mock", embedding_dim: 3, demo_mode: true };
    if (path === "/memory/sources" || path === "/memory/issues") return [];
    if (path === "/settings/models") throw new Error("not configured");
    if (path === "/interviews/sessions/session-1") return activeSession;
    if (path === "/settings/speech") throw new Error("not configured");
    return {};
  });
});

describe("语音引擎配置与模拟面试", () => {
  it("renders four ASR providers, applies a preset, and saves speech settings", async () => {
    apiRequestMock.mockImplementation(async (path: string, options?: RequestInit) => {
      if (path === "/auth/me") return { id: "user-1", email: "lin@example.com", name: "林知远", target_role: "backend", target_level: "campus" };
      if (path === "/settings/ai-status") return { llm_provider: "mock", llm_host: "系统配置", llm_model_fast: "mock-fast", llm_model_strong: "mock-strong", llm_api_key_configured: false, speech_provider: "mock", embedding_model: "mock", embedding_dim: 3, demo_mode: true };
      if (path === "/memory/sources" || path === "/memory/issues") return [];
      if (path === "/settings/models") throw new Error("not configured");
      if (path === "/settings/speech" && options?.method === "PUT") return {};
      if (path === "/settings/speech") return { asr_provider: "browser", tts_provider: "edge_tts", tts_voice: "zh-CN-YunxiNeural", tts_rate: "+0%", auto_vad: true, vad_silence_ms: 2000 };
      return {};
    });
    render(<SettingsPage />);
    fireEvent.click(await screen.findByRole("tab", { name: /语音引擎/ }));
    for (const label of ["浏览器原生语音", "OpenAI 兼容 ASR", "阿里云 DashScope", "本地开源 SenseVoice / FunASR"]) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    fireEvent.click(screen.getByRole("radio", { name: /OpenAI 兼容 ASR/ }));
    fireEvent.click(screen.getByRole("button", { name: "硅基流动 SenseVoice" }));
    expect(screen.getByLabelText("API Base URL")).toHaveValue("https://api.siliconflow.cn/v1");
    expect(screen.getByLabelText("模型名称")).toHaveValue("FunAudioLLM/SenseVoiceSmall");
    fireEvent.click(screen.getByRole("button", { name: "保存语音配置" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith("/settings/speech", expect.objectContaining({ method: "PUT" })));
  });

  it("offers voice controls, toggles auto VAD, and falls back when Edge TTS fails", async () => {
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/interviews/sessions/session-1") return activeSession;
      if (path === "/settings/speech") return { asr_provider: "browser", tts_provider: "edge_tts", tts_voice: "zh-CN-YunxiNeural", tts_rate: "+0%", auto_vad: true, vad_silence_ms: 2000 };
      return {};
    });
    const speech = { cancel: vi.fn(), speak: vi.fn() };
    vi.stubGlobal("SpeechSynthesisUtterance", class { constructor(readonly text: string) {} });
    Object.defineProperty(window, "speechSynthesis", { configurable: true, value: speech });
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    render(<InterviewRoomPage />);
    await screen.findByText("请解释 Redis 的持久化策略。");
    fireEvent.click(screen.getByRole("button", { name: "文字练习" }));
    expect(await screen.findByRole("button", { name: "开始语音回答" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "朗读当前问题" }));
    await waitFor(() => expect(fetch).toHaveBeenCalledWith(expect.stringContaining("/speech/tts"), expect.anything()));
    await waitFor(() => expect(speech.speak).toHaveBeenCalled());
    const autoVad = screen.getByRole("button", { name: /自动停顿结束：开/ });
    fireEvent.click(autoVad);
    expect(screen.getByRole("button", { name: /自动停顿结束：关/ })).toBeInTheDocument();
  });
});
