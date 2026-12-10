// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import WorkspaceLayout from "../app/(workspace)/layout";
import DashboardPage from "../app/(workspace)/dashboard/page";
import { saveAuthSession } from "../lib/auth";

const { replaceMock, pushMock, apiRequestMock, routerMock } = vi.hoisted(() => {
  const replaceMock = vi.fn();
  const pushMock = vi.fn();
  const apiRequestMock = vi.fn();
  return {
    replaceMock,
    pushMock,
    apiRequestMock,
    routerMock: { replace: replaceMock, push: pushMock, refresh: vi.fn() },
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => routerMock,
  usePathname: () => "/dashboard",
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("../lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

vi.mock("@xyflow/react", async () => {
  const ReactModule = await import("react");
  return {
    Background: () => null,
    Controls: () => null,
    MiniMap: () => null,
    MarkerType: { ArrowClosed: "arrowclosed" },
    ReactFlow: ({ nodes, onNodeClick }: { nodes: Array<Record<string, any>>; onNodeClick: (event: unknown, node: Record<string, any>) => void }) =>
      ReactModule.createElement(
        "div",
        { "data-testid": "knowledge-flow" },
        ...nodes.map((node) =>
          ReactModule.createElement(
            "button",
            {
              key: node.id,
              type: "button",
              onClick: (event: unknown) => onNodeClick(event, node),
            },
            `${node.data.label} ${node.data.score}`,
          ),
        ),
      ),
    ReactFlowProvider: ({ children }: { children: React.ReactNode }) => children,
  };
});

afterEach(cleanup);
beforeEach(() => {
  sessionStorage.clear();
  replaceMock.mockReset();
  pushMock.mockReset();
  apiRequestMock.mockReset();
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
});

const overview = {
  headline: {
    title: "Redis 持久化目前熟练（91 分）",
    subtitle: "还有 1 个高频缺口待补强",
    primary_cta: { label: "专项练习 Redis 持久化", href: "/interviews?focus=redis.persistence" },
    secondary_cta: { label: "查看最近复盘", href: "/interviews/session-1/report" },
  },
  urgent_interview: {
    application_id: "application-1",
    company: "青松科技",
    title: "后端开发二面",
    hours_left: 36,
    sprint_href: "/sprint/application-1",
  },
  timeline: [
    {
      id: "session-1",
      occurred_at: "2026-12-08T08:00:00Z",
      kind: "mock_interview",
      title: "模拟面试 · 82 分",
      detail: "Redis 持久化答错，已排入下次复测",
      href: "/interviews/session-1/report",
    },
  ],
  quick_cards: {
    schedule: { label: "面试日程", summary: "36h 后青松科技 · 本周共 2 场", href: "/schedule" },
    interviews: { label: "模拟面试", summary: "已练 5 场 · 上一场 82 分", href: "/interviews" },
    resumes: { label: "我的简历", summary: "2 份版本", href: "/resumes" },
    board: { label: "投递看板", summary: "进行中 4 · 进入面试 2", href: "/board" },
    library: { label: "资料库", summary: "已索引 4 份资料", href: "/library" },
  },
  open_issues_count: 1,
};

const graph = {
  nodes: [
    {
      id: "redis.persistence",
      type: "knowledge",
      position: { x: 0, y: 0 },
      data: {
        topic_key: "redis.persistence",
        label: "Redis 持久化",
        domain_group: "缓存与中间件",
        status: "mastered",
        score: 91,
        confidence: 0.83,
      },
    },
    {
      id: "redis.distributed_lock",
      type: "knowledge",
      position: { x: 0, y: 0 },
      data: {
        topic_key: "redis.distributed_lock",
        label: "Redis 分布式锁",
        domain_group: "缓存与中间件",
        status: "at_risk",
        score: 59,
        confidence: 0.69,
      },
    },
  ],
  edges: [
    {
      id: "persist-lock",
      source: "redis.persistence",
      target: "redis.distributed_lock",
      type: "related",
      data: { weight: 0.5 },
    },
  ],
  summary: { total: 2, mastered: 1, at_risk: 1, gap: 0, unassessed: 0 },
};

const nodeDetail = {
  state: {
    topic_key: "redis.persistence",
    topic_label: "Redis 持久化",
    domain_group: "缓存与中间件",
    status: "mastered",
    mastery_score: 91,
    confidence: 0.83,
    prob_below_threshold: 0.06,
    last_assessed_at: "2026-12-07T12:00:00Z",
    next_review_at: "2026-12-21T12:00:00Z",
  },
  issues: [{ issue_key: "issue-1", type: "knowledge_gap", title: "补充恢复边界", severity: "medium", status: "open", evidence_ids: [] }],
  recent_observations: [
    { id: "obs-1", quote: "我说明了 RDB 与 AOF 的恢复取舍。", observation_type: "answer_eval", score: 0.91, reliability: 0.8, source_type: "mock_interview", observed_at: "2026-12-07T12:00:00Z" },
  ],
  score_history: [{ observed_at: "2026-12-07T12:00:00Z", score: 0.91 }],
  related_resumes: [{ id: "resume-1", title: "后端主简历", version: 2 }],
};

describe("workspace shell and dashboard", () => {
  it("redirects an unauthenticated visitor to the login page", async () => {
    sessionStorage.clear();
    render(<WorkspaceLayout><p>Private workspace content</p></WorkspaceLayout>);

    await waitFor(() => expect(replaceMock).toHaveBeenCalledWith("/login"));
    expect(screen.queryByText("Private workspace content")).not.toBeInTheDocument();
  });

  it("opens the mobile navigation and Cmd/Ctrl+K command palette", async () => {
    apiRequestMock.mockResolvedValue(overview);
    render(<WorkspaceLayout><p>Workspace content</p></WorkspaceLayout>);

    const navButton = screen.getByRole("button", { name: "打开导航菜单" });
    fireEvent.click(navButton);
    expect(navButton).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByRole("navigation", { name: "工作台导航" })).toBeVisible();

    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    expect(screen.getByRole("dialog", { name: "快速跳转" })).toBeInTheDocument();
    expect(screen.getByRole("searchbox", { name: "搜索页面与内容" })).toBeInTheDocument();
  });

  it("opens personal settings from the user menu and keeps settings in quick search", async () => {
    apiRequestMock.mockResolvedValue(overview);
    render(<WorkspaceLayout><p>Workspace content</p></WorkspaceLayout>);

    fireEvent.click(screen.getByRole("button", { name: /林知远/ }));
    const accountMenu = screen.getByRole("menu", { name: "账户与个人设置" });
    expect(within(accountMenu).getByText("lin@example.com")).toBeInTheDocument();
    expect(within(accountMenu).getByRole("menuitem", { name: "AI 模型配置中心" })).toHaveAttribute("href", "/settings?tab=models");
    expect(within(accountMenu).getByRole("menuitem", { name: "退出登录" })).toBeInTheDocument();

    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    expect(screen.getByRole("button", { name: /设置与记忆/ })).toBeInTheDocument();
  });

  it("renders overview, switches compass views, and opens the evidence drawer", async () => {
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path === "/dashboard/overview") return overview;
      if (path === "/dashboard/graph") return graph;
      if (path === "/dashboard/graph/node/redis.persistence") return nodeDetail;
      throw new Error(`Unexpected API path: ${path}`);
    });
    render(<WorkspaceLayout><DashboardPage /></WorkspaceLayout>);

    expect(await screen.findByRole("heading", { name: overview.headline.title })).toBeInTheDocument();
    expect(screen.getByText("青松科技 · 36h · 突击包")).toBeInTheDocument();
    expect(screen.getAllByText("模拟面试 · 82 分").length).toBeGreaterThan(0);
    expect(screen.getAllByText("资料库").length).toBeGreaterThan(0);

    const relationships = screen.getByRole("tab", { name: "跨经历关联图" });
    fireEvent.click(relationships);
    expect(relationships).toHaveAttribute("aria-selected", "true");
    fireEvent.click(screen.getByRole("button", { name: /Redis 持久化 91/ }));

    expect(await screen.findByRole("dialog", { name: "Redis 持久化能力详情" })).toBeInTheDocument();
    expect(screen.getByText(/我说明了 RDB 与 AOF 的恢复取舍/)).toBeInTheDocument();
    expect(screen.getByText("补充恢复边界")).toBeInTheDocument();
  });
});
