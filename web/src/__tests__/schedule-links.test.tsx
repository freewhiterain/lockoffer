// @vitest-environment jsdom
import type { ReactNode } from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import BoardPage from "@/app/(workspace)/board/page";
import Dashboard from "@/app/(workspace)/dashboard/page";
import SchedulePage from "@/app/(workspace)/schedule/page";

vi.mock("next/navigation", () => ({
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
vi.mock("next/link", () => ({
  default: ({ children, href }: { children: ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  ),
}));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});

const meeting = {
  id: "event-1",
  application_id: "app1",
  title: "产品二面",
  event_type: "interview",
  status: "upcoming",
  start_at: new Date(2032, 2, 1, 9).toISOString(),
  end_at: new Date(2032, 2, 1, 10).toISOString(),
};
const href = "/schedule?event_id=event-1";
const card = {
  id: "app1",
  company: "青山",
  title: "产品经理",
  stage: "interview_2",
  next_interview_id: meeting.id,
  next_interview_at: meeting.start_at,
};

function setup({ urgent = null, status = 200 }: { urgent?: unknown; status?: number } = {}) {
  const requests: string[] = [];
  vi.stubGlobal("fetch", async (input: string, init: RequestInit = {}) => {
    const path = input.replace("/api/v1", "");
    requests.push((init.method ?? "GET") + " " + path);
    const ok = (data: unknown) => Response.json({ data });
    if (path === "/applications/board") {
      return ok({
        columns: [{ id: "interview", title: "面试", stages: [card.stage], items: [card] }],
        metrics: { total: 1, active: 1, interviewed: 1, interview_rate: 100, offers: 0 },
      });
    }
    if (path === "/dashboard/graph") return ok({ nodes: [], edges: [] });
    if (path === "/dashboard/overview") {
      return ok({
        headline: { title: "开始准备", primary_cta: { href: "/interviews" }, secondary_cta: {} },
        urgent_interview: urgent,
        quick_cards: { schedule: { href } },
        open_issues_count: 0,
        timeline: [],
      });
    }
    if (path === "/schedules/event-1") {
      if (status !== 200) return Response.json({ message: "日程不可用" }, { status });
      return ok(meeting);
    }
    if (path === "/schedules/event-2") {
      return ok({
        ...meeting,
        id: "event-2",
        title: "终面",
        start_at: new Date(2032, 5, 10, 8).toISOString(),
        end_at: new Date(2032, 5, 10, 9).toISOString(),
      });
    }
    if (path.startsWith("/schedules?")) return ok([meeting]);
    throw new Error(path);
  });
  return requests;
}

it("看板的面试日期和工作台的日程提醒都直达已有面试", async () => {
  setup();
  const board = render(<BoardPage />);
  expect(await screen.findByRole("link", { name: /^面试 / })).toHaveAttribute("href", href);
  board.unmount();
  render(<Dashboard />);
  expect(await screen.findByRole("link", { name: "我的日程" })).toHaveAttribute("href", href);
});

it.each([
  [59, "59 分钟", null],
  [60, "1 小时", "app1"],
  [61, "1 小时 1 分钟", "app1"],
  [120, "2 小时", null],
] as const)("工作台距面试 %i 分钟，保留独立日程和投递入口", async (minutes, label, id) => {
  setup({
    urgent: {
      event_id: meeting.id,
      title: meeting.title,
      application_id: id,
      minutes_left: minutes,
      hours_left: Math.ceil(minutes / 60),
      sprint_href: "/sprint/app1",
    },
  });
  render(<Dashboard />);
  expect(await screen.findByRole("link", { name: "查看日程" })).toHaveAttribute("href", href);
  expect(screen.getByText("距下场面试 " + label)).toBeInTheDocument();
  expect(!!screen.queryByRole("link", { name: "进入面试冲刺" })).toBe(!!id);
});

it("跨月链接定位到面试当天，只请求目标月份并修改原日程", async () => {
  window.history.replaceState(null, "", href);
  const requests = setup();
  render(<SchedulePage />);
  await screen.findByRole("dialog", { name: "编辑日程" });
  expect(screen.getByLabelText("开始时间")).toHaveValue("2032-03-01T09:00");
  expect(screen.getByLabelText("关联投递")).toHaveValue("app1");
  expect(screen.getByText("2032 年 3 月")).toBeInTheDocument();
  expect(await screen.findByLabelText("2032-03-01，1 项日程")).toHaveAttribute("aria-pressed", "true");
  const ranges = requests.filter((request) => request.startsWith("GET /schedules?"));
  expect(ranges).toHaveLength(1);
  const params = new URLSearchParams(ranges[0].split("?")[1]);
  expect(params.get("from")! <= meeting.start_at && meeting.start_at < params.get("to")!).toBe(true);
  fireEvent.change(screen.getByLabelText("标题"), { target: { value: "产品终面" } });
  fireEvent.click(screen.getByRole("button", { name: "保存日程" }));
  await screen.findByText("日程已保存");
  expect(window.location.search).toBe("");
  expect(requests.filter((request) => !request.startsWith("GET "))).toEqual(["PATCH /schedules/event-1"]);
});

it("同页切换面试和浏览器前进后退均重读目标，退出后刷新不再弹窗", async () => {
  const requests = setup();
  window.history.replaceState(null, "", href);
  const view = render(<SchedulePage />);
  async function travel(direction: "back" | "forward") {
    await new Promise<void>((resolve) => {
      window.addEventListener("popstate", () => resolve(), { once: true });
      window.history[direction]();
    });
    view.rerender(<SchedulePage />);
  }
  await screen.findByDisplayValue(meeting.title);
  fireEvent.change(screen.getByLabelText("标题"), { target: { value: "正在编辑" } });
  fireEvent.click(screen.getByRole("button", { name: "删除日程" }));
  window.history.pushState(null, "", "/schedule?event_id=event-2&source=search#agenda");
  view.rerender(<SchedulePage />);
  expect(await screen.findByDisplayValue("终面")).toBeVisible();
  expect(screen.getByText("2032 年 6 月")).toBeVisible();
  expect(screen.queryByText("确认删除")).not.toBeInTheDocument();
  await travel("back");
  expect(await screen.findByDisplayValue(meeting.title)).toBeVisible();
  await travel("forward");
  expect(await screen.findByDisplayValue("终面")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "关闭" }));
  expect(window.location.search + window.location.hash).toBe("?source=search#agenda");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  view.unmount();
  render(<SchedulePage />);
  await screen.findByRole("button", { name: "今天" });
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(requests.filter((request) => request.startsWith("GET /schedules/"))).toEqual([
    "GET /schedules/event-1", "GET /schedules/event-2",
    "GET /schedules/event-1", "GET /schedules/event-2",
  ]);
});

it("删除成功后清理直达参数，避免刷新后重新编辑或误建日程", async () => {
  const requests = setup();
  window.history.replaceState(null, "", href + "&application_id=app1&ref=board");
  render(<SchedulePage />);
  fireEvent.click(await screen.findByRole("button", { name: "删除日程" }));
  fireEvent.click(screen.getByRole("button", { name: "确认删除" }));
  expect(await screen.findByText("日程已删除")).toBeVisible();
  expect(window.location.search).toBe("?ref=board");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  expect(requests.filter((request) => request.startsWith("DELETE"))).toEqual(["DELETE /schedules/event-1"]);
});

it.each([403, 404])("面试链接返回 %i 时不回退到新建日程", async (status) => {
  window.history.replaceState(null, "", href + "&application_id=app1");
  setup({ status });
  render(<SchedulePage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("日程不可用");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});

it("空面试编号不发起查找，也不创建日程", async () => {
  window.history.replaceState(null, "", "/schedule?event_id=&application_id=app1");
  const requests = setup();
  render(<SchedulePage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("日程链接无效");
  expect(requests).not.toContain("GET /schedules/");
  expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
});
