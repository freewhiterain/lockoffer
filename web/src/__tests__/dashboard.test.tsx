// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  render,
  screen,
  fireEvent,
  within,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import Dashboard from "@/app/(workspace)/dashboard/page";
import { apiRequest } from "@/lib/api";
vi.mock("@/lib/api", () => ({ apiRequest: vi.fn() }));
vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: React.AnchorHTMLAttributes<HTMLAnchorElement>) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));
afterEach(() => {
  cleanup();
  vi.resetAllMocks();
});
const node = {
  id: "r",
  data: {
    topic_key: "r",
    domain_group: "高并发",
    label: "缓存穿透",
    status: "at_risk",
    score: 45,
  },
};
const base = {
  headline: {
    title: "开始准备",
    primary_cta: { href: "/interviews" },
    secondary_cta: { href: "/resumes", label: "完善简历" },
  },
  quick_cards: {},
  open_issues_count: 0,
  timeline: [],
};
function setup(urgent: unknown = null, nodes: (typeof node)[] = []) {
  vi.mocked(apiRequest).mockImplementation(async (path) =>
    path.endsWith("overview")
      ? { ...base, urgent_interview: urgent }
      : path.endsWith("graph")
        ? { nodes, edges: [] }
        : {
            state: {
              topic_label: "缓存穿透",
              confidence: 0.72,
              mastery_score: 45,
            },
            issues: [],
            related_resumes: [],
            score_history: [],
            recent_observations: [
              {
                id: "q",
                quote: "缺少过滤策略",
                score: 0.45,
                observed_at: "2026-12-10",
              },
            ],
          },
  );
}
it("uses live urgency and opens evidence from filtered knowledge topics", async () => {
  setup(
    {
      application_id: "a",
      title: "后端一面",
      hours_left: 2,
      sprint_href: "/sprint/a",
    },
    [node],
  );
  render(<Dashboard />);
  expect(
    await screen.findByRole("link", { name: "进入面试冲刺" }),
  ).toHaveAttribute("href", "/sprint/a");
  fireEvent.click(screen.getByRole("button", { name: "列表" }));
  const search = screen.getByRole("searchbox", { name: "搜索考点" });
  fireEvent.change(search, { target: { value: "zzz" } });
  expect(screen.getByText("没有匹配的考点")).toBeInTheDocument();
  fireEvent.change(search, { target: { value: "缓存" } });
  fireEvent.click(screen.getByRole("button", { name: /缓存穿透.*45/ }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("缺少过滤策略")).toBeInTheDocument();
  expect(
    within(dialog).getByRole("link", { name: "专项练习" }),
  ).toHaveAttribute("href", "/interviews?focus=r");
});
it("recovers a failed overview and avoids an invalid sprint route for a standalone event", async () => {
  setup({
    application_id: null,
    title: "线上面试",
    hours_left: 1,
    sprint_href: "/sprint",
  });
  vi.mocked(apiRequest).mockRejectedValueOnce(new Error("请求超时"));
  render(<Dashboard />);
  fireEvent.click(await screen.findByText("重试"));
  expect(await screen.findByRole("link", { name: "查看日程" })).toHaveAttribute(
    "href",
    "/schedule",
  );
  expect(screen.getByRole("link", { name: "选择第一道题" })).toHaveAttribute(
    "href",
    "/question-bank",
  );
});
it("guides first-time users without inventing activity", async () => {
  setup();
  render(<Dashboard />);
  expect(await screen.findByRole("link", { name: "完善简历" })).toHaveAttribute(
    "href",
    "/resumes",
  );
  expect(screen.getByRole("link", { name: "上传面试录音" })).toHaveAttribute(
    "href",
    "/reviews/upload",
  );
});
