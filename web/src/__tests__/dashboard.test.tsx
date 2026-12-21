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
import BoardPage from "@/app/(workspace)/board/page";
import Dashboard from "@/app/(workspace)/dashboard/page";
import { apiRequest } from "@/lib/api";
vi.mock("@/lib/api", () => ({ apiRequest: vi.fn() }));
vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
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
  window.history.replaceState(null, "", "/");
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
    practice_topics: [],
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
it("搜索可直达考点，同页切换或返回时更换详情，关闭只清除考点参数", async () => {
  setup();
  const first = "/dashboard?mode=list&topic=redis.persistence#skills";
  window.history.replaceState(null, "", first);
  const view = render(<Dashboard />);
  const link = () => screen.findByRole("link", { name: "专项练习" });
  expect(await link()).toHaveAttribute("href", "/interviews?focus=redis.persistence");
  window.history.pushState(null, "", "/dashboard?topic=queue");
  view.rerender(<Dashboard />);
  expect(await link()).toHaveAttribute("href", "/interviews?focus=queue");
  window.history.replaceState(null, "", first);
  view.rerender(<Dashboard />);
  expect(await link()).toHaveAttribute("href", "/interviews?focus=redis.persistence");
  fireEvent.keyDown(screen.getByRole("dialog"), { key: "Escape" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(window.location.search + window.location.hash).toBe("?mode=list#skills");
});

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

const topics = [
  {
    topic_key: "queue",
    topic_label: "消息队列",
    status: "proficient",
    mastery_score: 73,
    href: "/interviews?focus=queue",
  },
  {
    topic_key: "r",
    topic_label: "缓存穿透",
    status: "at_risk",
    mastery_score: 45,
    href: "/interviews?focus=r",
  },
  {
    topic_key: "c++",
    topic_label: "C++",
    status: "gap",
    mastery_score: 32,
    href: "/interviews?focus=c%2B%2B",
  },
];
const recommended = {
  ...base,
  headline: {
    ...base.headline,
    primary_cta: { label: "专项练习 消息队列", href: topics[0].href },
    secondary_cta: { label: "查看能力图谱", href: "/dashboard" },
    practice_topics: topics,
  },
};

it("今日练习沿用概览中的优先级和链接，首项与主按钮一致", async () => {
  setup(null, [node]);
  vi.mocked(apiRequest).mockResolvedValueOnce(recommended);
  render(<Dashboard />);
  const primary = await screen.findByRole("link", { name: "开始专项练习" });
  const practice = within(screen.getByRole("region", { name: "今日练习" }));
  const links = practice.getAllByRole("link", { name: /^练习/ });
  expect(links.map((link) => link.getAttribute("href"))).toEqual(
    topics.map((topic) => topic.href),
  );
  expect(links[0]).toHaveAttribute("href", primary.getAttribute("href"));
  expect(practice.getAllByRole("button").map((item) => item.textContent)).toEqual(
    topics.map((topic) => topic.topic_label),
  );
  fireEvent.click(practice.getByRole("button", { name: "缓存穿透" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("缺少过滤策略")).toBeInTheDocument();
  expect(apiRequest).toHaveBeenCalledWith("/dashboard/graph/node/r", expect.anything());
});

it("没有推荐时，即使图谱有薄弱考点也不自行添加练习", async () => {
  setup(null, [node]);
  render(<Dashboard />);
  await screen.findByRole("button", { name: /缓存穿透.*45/ });
  expect(screen.getByRole("link", { name: "选择第一道题" })).toHaveAttribute(
    "href",
    "/question-bank",
  );
  expect(screen.queryByRole("link", { name: "练习缓存穿透" })).not.toBeInTheDocument();
});

it("图谱失败时保留今日练习，重试只刷新图谱", async () => {
  setup(null, [node]);
  vi.mocked(apiRequest)
    .mockResolvedValueOnce(recommended)
    .mockRejectedValueOnce(new Error("图谱加载失败"));
  render(<Dashboard />);
  const alert = await screen.findByRole("alert");
  expect(alert.closest("#skills")).not.toBeNull();
  const first = screen.getByRole("link", { name: "练习消息队列" });
  expect(first).toHaveAttribute("href", topics[0].href);
  fireEvent.click(within(alert).getByRole("button", { name: "重试" }));
  await screen.findByRole("button", { name: /缓存穿透.*45/ });
  expect(screen.getByRole("link", { name: "练习消息队列" })).toBe(first);
  expect(vi.mocked(apiRequest).mock.calls.map(([path]) => path)).toEqual([
    "/dashboard/overview",
    "/dashboard/graph",
    "/dashboard/graph",
  ]);
});

it("看板标明当前面试或 Offer 的数量及占全部记录的比例", async () => {
  vi.mocked(apiRequest).mockResolvedValueOnce({
    columns: [],
    metrics: { total: 7, active: 3, interviewed: 2, interview_rate: 28.6, offers: 1 },
  });
  render(<BoardPage />);
  expect(await screen.findByText("当前面试或 Offer 2 个，占全部记录 28.6%")).toBeInTheDocument();
  expect(screen.getByText("其中 Offer 1 个")).toBeInTheDocument();
  expect(screen.queryByText(/面试率|进入面试/)).not.toBeInTheDocument();
});
