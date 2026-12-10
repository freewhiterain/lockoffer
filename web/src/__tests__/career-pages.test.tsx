// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import JobInboxPage from "../components/career/JobInboxPage";
import ApplicationBoardPage from "../components/career/ApplicationBoardPage";
import { resolveBoardDrop } from "../lib/career";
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
});

const parsedJob = {
  id: "job-1",
  company: "青松科技",
  title: "后端开发工程师",
  role_category: "software",
  employment_type: "campus",
  city: "台北",
  salary_range: "月薪 60k-80k",
  parsed_requirements: [
    { text: "熟悉 Python", skill_tag: "Python", must_have: true, type: "technical" },
  ],
};

const board = {
  metrics: { total: 1, active: 1, interviewed: 0, offers: 0, interview_rate: 0 },
  columns: [
    { id: "wishlist", title: "待投递", stages: ["wishlist"], items: [{ ...parsedJob, id: "application-1", job_id: "job-1", stage: "wishlist", position_order: 0, resume_id: null, resume_title: null, resume_version: null, deadline_at: null, next_interview_at: null, notes: null }] },
    { id: "applied", title: "已投递 / 筛选中", stages: ["applied", "screening"], items: [] },
    { id: "written_test", title: "笔试 / 测评", stages: ["written_test"], items: [] },
    { id: "interview_1", title: "一面", stages: ["interview_1"], items: [] },
    { id: "interview_2_3", title: "二面 / 三面", stages: ["interview_2", "interview_3"], items: [] },
    { id: "hr", title: "HR 面", stages: ["hr"], items: [] },
    { id: "offer_archived", title: "Offer / 已归档", stages: ["offer", "rejected"], items: [] },
  ],
};

describe("JD 收件箱", () => {
  it("pastes a JD, previews parsed content, and adds it to the board", async () => {
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/jobs?page=1&page_size=100") return { items: [parsedJob], total: 1, page: 1, page_size: 100 };
      if (path === "/jobs/parse") return parsedJob;
      if (path === "/applications") return { id: "application-1" };
      return {};
    });
    render(<JobInboxPage />);
    const input = await screen.findByRole("textbox", { name: "粘贴 JD 文本" });
    fireEvent.paste(input, {
      clipboardData: { getData: () => "青松科技招聘后端工程师，要求熟悉 Python 服务开发和 PostgreSQL。" },
    });
    expect(await screen.findByRole("dialog", { name: "JD 解析预览" })).toBeInTheDocument();
    expect(screen.getByText("青松科技")).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog", { name: "JD 解析预览" })).getByRole("button", { name: "加入投递看板" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith("/applications", expect.objectContaining({ method: "POST" })));
    expect(pushMock).toHaveBeenCalledWith("/board");
  });
});

describe("投递看板", () => {
  it("moves an application by keyboard control and offers quick scheduling", async () => {
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/applications/board") return board;
      if (path.endsWith("/move")) return { ...board.columns[0].items[0], suggest_schedule: true };
      return {};
    });
    render(<ApplicationBoardPage />);
    const stage = await screen.findByRole("combobox", { name: "青松科技 后端开发工程师 投递阶段" });
    fireEvent.click(stage);
    fireEvent.click(screen.getByRole("option", { name: "一面" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith(
      "/applications/application-1/move",
      expect.objectContaining({ method: "PATCH", body: JSON.stringify({ target_stage: "interview_1", target_order: 9999 }) }),
    ));
    expect(await screen.findByRole("dialog", { name: "快捷创建面试日程" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "前往面试日程" }));
    expect(pushMock).toHaveBeenCalledWith("/schedule?application_id=application-1");
  });
});

describe("看板拖放映射", () => {
  it("maps a drop onto a column to its default stage and position", () => {
    const result = resolveBoardDrop(board, "application-1", "applied");
    expect(result).toEqual({ target_stage: "applied", target_order: 0 });
  });
});
