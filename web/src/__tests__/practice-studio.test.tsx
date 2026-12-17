// @vitest-environment jsdom
import React from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import QuestionBankPage from "@/app/(workspace)/question-bank/page";

const nav = vi.hoisted(() => ({ params: new URLSearchParams(), push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.params,
  useRouter: () => nav,
  useParams: () => ({ sessionId: "abc" }),
}));
vi.mock("next/link", () => ({
  default: ({ children, href }: { children: React.ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  ),
}));

function ok(data: unknown) {
  return new Response(JSON.stringify({ code: 0, data }), { status: 200 });
}
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
  nav.params = new URLSearchParams();
});

describe("面试题库", () => {
  it("组合筛选、选择题目、切换参考回答并保留专项练习入口", async () => {
    const user = userEvent.setup();
    const item = {
      id: "q1",
      topic_key: "redis.lock",
      question_text: "如何实现分布式锁？",
      difficulty_level: 2,
      topic_label: "分布式锁",
      reference_outline: "互斥、过期时间与续期。",
    };
    const fetchMock = vi.fn(async (_input: RequestInfo | URL) =>
      ok({
        items: [{ ...item, id: "q2", question_text: "另一题" }, item],
        total: 2,
        page: 1,
        page_size: 12,
      }),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<QuestionBankPage />);
    expect(await screen.findByRole("button", { name: /如何实现分布式锁/ })).toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "岗位方向" }), "backend");
    await user.selectOptions(screen.getByRole("combobox", { name: "题目难度" }), "2");
    await user.type(screen.getByRole("textbox", { name: "搜索题目" }), "分布式锁");
    await user.click(screen.getByRole("button", { name: "搜索" }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([input]) => {
          const params = new URL(String(input), "http://localhost").searchParams;
          return (
            params.get("q") === "分布式锁" &&
            params.get("role_category") === "backend" &&
            params.get("difficulty_level") === "2"
          );
        }),
      ).toBe(true),
    );
    await user.click(await screen.findByRole("button", { name: /如何实现分布式锁/ }));
    const button = screen.getByRole("button", { name: /参考回答框架/ });
    expect(button).toHaveAttribute("aria-expanded", "false");
    await user.click(button);
    expect(button).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("互斥、过期时间与续期。")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "练习这个考点" })).toHaveAttribute(
      "href",
      "/interviews?focus=redis.lock",
    );
  });
  it("联网必须单独选择，评价不会自动贡献", async () => {
    const user = userEvent.setup();
    const requests: Array<[string, unknown]> = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (path: string, init?: RequestInit) => {
        requests.push([path, JSON.parse(String(init?.body))]);
        if (path.endsWith("/feedback")) return ok({ feedback: "useful" });
        return ok({
          items: [{ source_id: "q", source_type: "web", question_text: "解释设备同步", title: "原文" }],
          role_title: "工业视觉",
          note: "可用",
        });
      }),
    );
    nav.params.set("tab", "discover");
    render(<QuestionBankPage />);
    await user.type(screen.getByRole("textbox"), "工业视觉");
    await user.click(screen.getByText("查找面试题"));
    expect(requests[0][1]).toMatchObject({ role_title: "工业视觉", allow_web: false });
    await user.click(screen.getByRole("checkbox"));
    await user.click(screen.getByText("查找面试题"));
    expect(requests[1][1]).toMatchObject({ allow_web: true });
    await user.click(await screen.findByText("有用"));
    expect(requests.slice(2)).toEqual([
      ["/api/v1/interviews/question-bank/candidates/q/feedback", { feedback: "useful" }],
    ]);
  });
});
