// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import QuestionBankPage from "../app/(workspace)/question-bank/page";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, routerMock } = vi.hoisted(() => ({
  apiRequestMock: vi.fn(),
  routerMock: { replace: vi.fn(), push: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => routerMock }));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

const questions = [
  {
    id: "q-1",
    topic_label: "缓存设计",
    domain_group: "后端",
    role_category: "backend",
    difficulty_level: 2,
    company_tags: ["字节跳动", "腾讯"],
    question_text: "请设计一个高并发缓存系统，并说明缓存一致性如何保障。",
    rubric: [{ point: "明确一致性目标", weight: 35, detail: "结合业务说明最终一致或强一致。" }],
    followups: ["缓存击穿如何处理？"],
    common_pitfalls: ["忽略热点 Key"],
    reference_outline: "先明确读写路径，再讨论一致性和故障降级。",
  },
  {
    id: "q-2",
    topic_label: "算法基础",
    domain_group: "AI与算法",
    role_category: "algorithm",
    difficulty_level: 1,
    company_tags: ["美团"],
    question_text: "解释二分查找的边界处理。",
    rubric: [],
    followups: [],
    common_pitfalls: [],
    answer_framework: "定义循环不变量。",
  },
];

afterEach(cleanup);
beforeEach(() => {
  sessionStorage.clear();
  apiRequestMock.mockReset();
  routerMock.replace.mockReset();
  routerMock.push.mockReset();
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
  apiRequestMock.mockResolvedValue({ items: questions, total: 2, page: 1, page_size: 20 });
});

describe("精修题库", () => {
  it("loads questions, selects a question and reveals then hides its answer framework", async () => {
    render(<QuestionBankPage />);

    expect(await screen.findByRole("button", { name: /缓存设计/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /缓存设计/ }));
    expect(screen.getByText("明确一致性目标")).toBeInTheDocument();
    expect(screen.queryByText(questions[0].reference_outline!)).not.toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "显示参考思路" }));
    expect(screen.getByText(questions[0].reference_outline!)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "收起参考思路" }));
    expect(screen.queryByText(questions[0].reference_outline!)).not.toBeInTheDocument();
  });

  it("filters questions by search, role and difficulty", async () => {
    render(<QuestionBankPage />);
    await screen.findByRole("button", { name: /缓存设计/ });

    fireEvent.change(screen.getByRole("searchbox", { name: "搜索题目" }), {
      target: { value: "高并发缓存" },
    });
    fireEvent.click(screen.getByRole("button", { name: "搜索" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenLastCalledWith(
      expect.stringContaining("q=%E9%AB%98%E5%B9%B6%E5%8F%91%E7%BC%93%E5%AD%98"),
      expect.objectContaining({ accessToken: "access-token" }),
    ));

    fireEvent.click(screen.getByRole("button", { name: "后端" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenLastCalledWith(
      expect.stringContaining("role_category=backend"),
      expect.anything(),
    ));
    fireEvent.click(screen.getByRole("button", { name: "L2 进阶" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenLastCalledWith(
      expect.stringContaining("difficulty_level=2"),
      expect.anything(),
    ));
  });
});
