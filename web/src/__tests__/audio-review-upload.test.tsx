// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AudioReviewUploadPage from "../components/review/AudioReviewUploadPage";
import { validateAudioFile } from "../lib/reviews";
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
  URL.createObjectURL = vi.fn(() => "blob:recording-preview");
  URL.revokeObjectURL = vi.fn();
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
  apiRequestMock.mockImplementation(async (path: string) => {
    if (path === "/applications/board") {
      return { columns: [{ id: "interview_1", items: [{ id: "application-1", company: "青松科技", title: "后端工程师" }] }] };
    }
    if (path.startsWith("/jobs/")) return { status: "completed", progress: 100, error_message: null };
    return { session_id: "session-1", job_id: "job-1" };
  });
});

describe("真实面试录音上传", () => {
  it("accepts supported formats through 150 MiB and rejects unsupported or oversized files", () => {
    expect(validateAudioFile(new File(["audio"], "round.MP3", { type: "audio/mpeg" }))).toBeNull();
    expect(validateAudioFile({ name: "round.webm", size: 150 * 1024 * 1024 })).toBeNull();
    expect(validateAudioFile({ name: "notes.txt", size: 10 })).toMatch(/MP3/);
    expect(validateAudioFile({ name: "round.wav", size: 150 * 1024 * 1024 + 1 })).toMatch(/150 MiB/);
  });

  it("previews and uploads the selected recording with an optional application, then follows progress to the report", async () => {
    const jobProgress = [15, 45, 70, 88, 100];
    let pollCount = 0;
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/applications/board") {
        return { columns: [{ id: "interview_1", items: [{ id: "application-1", company: "青松科技", title: "后端工程师" }] }] };
      }
      if (path === "/reviews/upload-audio") return { session_id: "session-1", job_id: "job-1" };
      const progress = jobProgress[Math.min(pollCount++, jobProgress.length - 1)];
      return { status: progress === 100 ? "completed" : "processing", progress, error_message: null };
    });
    render(<AudioReviewUploadPage pollIntervalMs={0} />);
    const file = new File(["recorded audio"], "round.m4a", { type: "audio/mp4" });
    fireEvent.change(screen.getByLabelText("选择录音文件"), { target: { files: [file] } });

    expect(await screen.findByLabelText("录音预览")).toHaveAttribute("src", "blob:recording-preview");
    fireEvent.click(await screen.findByRole("combobox", { name: "关联投递（可选）" }));
    fireEvent.click(screen.getByRole("option", { name: "青松科技 · 后端工程师" }));
    fireEvent.click(screen.getByRole("button", { name: "开始录音复盘" }));

    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith(
      "/reviews/upload-audio",
      expect.objectContaining({ method: "POST", accessToken: "access-token", body: expect.any(FormData) }),
    ));
    const upload = apiRequestMock.mock.calls.find(([path]) => path === "/reviews/upload-audio");
    expect((upload?.[1].body as FormData).get("file")).toMatchObject({ name: file.name, size: file.size, type: file.type });
    expect((upload?.[1].body as FormData).get("application_id")).toBe("application-1");
    expect(await screen.findByText("正在生成复盘报告")).toBeInTheDocument();
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/interviews/session-1/report"));
    expect(pollCount).toBe(5);
    expect(screen.getByText("问答切分")).toBeInTheDocument();
    expect(apiRequestMock).toHaveBeenCalledWith("/jobs/job-1", expect.objectContaining({ accessToken: "access-token", signal: expect.any(AbortSignal) }));
  });

  it("shows a recoverable failed state and starts a fresh upload when retried", async () => {
    let uploadCount = 0;
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/applications/board") return { columns: [] };
      if (path === "/reviews/upload-audio") {
        uploadCount += 1;
        return { session_id: `session-${uploadCount}`, job_id: `job-${uploadCount}` };
      }
      return uploadCount === 1
        ? { status: "failed", progress: 45, error_message: "录音无法识别，请检查文件后重试" }
        : { status: "completed", progress: 100, error_message: null };
    });
    render(<AudioReviewUploadPage pollIntervalMs={0} />);
    fireEvent.change(screen.getByLabelText("选择录音文件"), {
      target: { files: [new File(["audio"], "round.wav", { type: "audio/wav" })] },
    });
    fireEvent.click(screen.getByRole("button", { name: "开始录音复盘" }));

    expect(await screen.findByText("录音无法识别，请检查文件后重试")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "重新上传" }));
    await waitFor(() => expect(uploadCount).toBe(2));
    await waitFor(() => expect(pushMock).toHaveBeenCalledWith("/interviews/session-2/report"));
  });
});
