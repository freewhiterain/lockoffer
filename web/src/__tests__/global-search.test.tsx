// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import AppShell from "@/components/shell/AppShell";
import { clearAuthSession, saveAuthSession } from "@/lib/auth";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  usePathname: () => "/dashboard",
  useRouter: () => router,
}));
vi.mock("next/link", () => ({
  default: (props: React.ComponentProps<"a">) => <a {...props} />,
}));

const first = { kind: "job", title: "数据研发", subtitle: "青山", href: "/jobs?job_id=1" };
const second = { ...first, subtitle: "远岫", href: "/jobs?job_id=2" };
const response = (...items: unknown[]) => Response.json({ data: { items } });
const request = vi.fn<typeof fetch>();
const tick = async (ms = 250) => {
  await act(async () => { await vi.advanceTimersByTimeAsync(ms); });
};
const search = (field: HTMLElement, value: string) => fireEvent.change(field, { target: { value } });
const key = (field: HTMLElement, key: string) => fireEvent.keyDown(field, { key });
const results = () => within(screen.getByRole("toolbar", { name: "搜索结果" }));

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("fetch", request.mockReset());
  saveAuthSession({
    access_token: "access",
    refresh_token: "refresh",
    user: { id: "user", name: "林", email: "lin@example.org" },
  });
  render(<AppShell>内容</AppShell>);
});

afterEach(() => {
  cleanup();
  clearAuthSession();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function open() {
  fireEvent.keyDown(document, { key: "k", metaKey: true });
  return screen.getByRole("searchbox", { name: "搜索页面与功能" });
}

it("页面别名即时可用，快速跳转和空白输入都不会提交搜索", async () => {
  const field = open();
  expect(field).toHaveFocus();
  search(field, "   ");
  await tick();
  search(field, "岗位");
  expect(results().getByRole("button", { name: "职位收藏" })).toHaveAttribute("aria-current", "true");
  key(field, "Enter");
  expect(router.push).toHaveBeenCalledExactlyOnceWith("/jobs");
  await tick();
  expect(request).not.toHaveBeenCalled();
});

it("只发送停顿后的关键词，同名岗位按副标题区分，方向键环绕并保持搜索框焦点", async () => {
  request.mockResolvedValueOnce(response(first, second));
  const field = open();
  search(field, "岗");
  await tick(180);
  search(field, " 岗位 ");
  await tick(190);
  expect(request).not.toHaveBeenCalled();
  expect(screen.getByRole("status")).toHaveTextContent("正在搜索");
  await tick(60);
  expect(request).toHaveBeenCalledExactlyOnceWith(
    "/api/v1/search",
    expect.objectContaining({ method: "POST", body: JSON.stringify({ query: "岗位" }) }),
  );
  const rows = results().getAllByRole("button");
  expect(rows).toHaveLength(3);
  expect(rows[0]).toHaveTextContent("职位收藏");
  expect(rows[1]).toHaveAccessibleName(/数据研发.*青山.*岗位/);
  expect(rows[2]).toHaveAccessibleName(/数据研发.*远岫.*岗位/);
  expect(field).toHaveAttribute("aria-controls", rows[0].parentElement!.id);
  key(field, "ArrowUp");
  expect(field).toHaveFocus();
  expect(field).toHaveAttribute("aria-activedescendant", rows[2].id);
  expect(rows[2]).toHaveAttribute("aria-current", "true");
  key(field, "ArrowDown");
  expect(rows[0]).toHaveAttribute("aria-current", "true");
  key(field, "ArrowDown");
  key(field, "Enter");
  expect(router.push).toHaveBeenCalledExactlyOnceWith(first.href);
});

it("中文组词期间不发请求、不选中页面，确认后才搜索", async () => {
  request.mockResolvedValueOnce(response());
  const field = open();
  fireEvent.compositionStart(field);
  search(field, "jian");
  await tick();
  search(field, "简");
  key(field, "Enter");
  key(field, "Escape");
  await tick();
  expect(router.push).not.toHaveBeenCalled();
  expect(request).not.toHaveBeenCalled();
  expect(field).toHaveFocus();
  fireEvent.compositionEnd(field);
  await tick();
  expect(request).toHaveBeenCalledOnce();
  expect(request.mock.calls[0][1]?.body).toBe(JSON.stringify({ query: "简" }));
  fireEvent.keyDown(field, { key: "Enter", isComposing: true });
  expect(router.push).not.toHaveBeenCalled();
});

it("旧响应晚到也不会覆盖新结果，清空后立即移除个人内容", async () => {
  let finish!: (result: Response) => void;
  request
    .mockReturnValueOnce(new Promise((resolve) => { finish = resolve; }))
    .mockResolvedValueOnce(response(second));
  const field = open();
  search(field, "青山");
  await tick();
  search(field, "远岫");
  expect(request.mock.calls[0][1]?.signal?.aborted).toBe(true);
  await tick();
  await act(async () => finish(response(first)));
  expect(results().getByRole("button", { name: /远岫/ })).toBeInTheDocument();
  expect(results().queryByRole("button", { name: /青山/ })).toBeNull();
  search(field, "");
  expect(results().queryByRole("button", { name: /远岫/ })).toBeNull();
  await tick();
  expect(request).toHaveBeenCalledTimes(2);
});

it("搜索失败保留页面，原词重试后支持按钮焦点移动和点击", async () => {
  request
    .mockResolvedValueOnce(Response.json({ message: "服务暂不可用" }, { status: 503 }))
    .mockResolvedValueOnce(response(first, second));
  const field = open();
  search(field, "岗位");
  await tick();
  const alert = screen.getByRole("alert");
  expect(results().getByRole("button", { name: "职位收藏" })).toBeEnabled();
  fireEvent.click(within(alert).getByRole("button", { name: "重试" }));
  expect(field).toHaveFocus();
  await tick();
  expect(request.mock.calls[1][1]?.body).toBe(request.mock.calls[0][1]?.body);
  expect(screen.queryByRole("alert")).toBeNull();
  const rows = results().getAllByRole("button");
  act(() => rows[0].focus());
  key(rows[0], "ArrowUp");
  expect(rows[2]).toHaveFocus();
  fireEvent.click(rows[2]);
  expect(router.push).toHaveBeenCalledExactlyOnceWith(second.href);
});

it("无匹配结果时回车无操作，Esc 返回触发按钮，输入限制 80 字", async () => {
  request.mockResolvedValueOnce(response());
  const button = screen.getByRole("button", { name: "快速查找" });
  button.focus();
  fireEvent.click(button);
  const field = screen.getByRole("searchbox");
  search(field, "舟".repeat(81));
  await tick();
  expect(request.mock.calls[0][1]?.body).toBe(JSON.stringify({ query: "舟".repeat(80) }));
  expect(screen.getByRole("status")).toHaveTextContent("没有匹配");
  expect(field).not.toHaveAttribute("aria-activedescendant");
  key(field, "Enter");
  expect(router.push).not.toHaveBeenCalled();
  key(field, "Escape");
  expect(button).toHaveFocus();
});

it.each([
  ["resume", "简历", "/resumes/r"],
  ["document", "资料", "/library?document_id=d"],
  ["topic", "考点", "/dashboard?topic=redis.persistence"],
  ["schedule", "日程", "/schedule?event_id=e"],
])("通过 %s 结果跳转前只检查一次未保存修改", async (kind, label, href) => {
  const hit = { kind, title: "相关内容", subtitle: "青山", href };
  request.mockResolvedValueOnce(response(hit)).mockResolvedValueOnce(response(hit));
  const cancel = vi.fn((e: Event) => e.preventDefault());
  window.addEventListener("lockoffer:before-leave", cancel, { once: true });
  const field = open();
  search(field, "青山");
  await tick();
  fireEvent.click(results().getByRole("button", { name: new RegExp(label) }));
  expect(cancel).toHaveBeenCalledOnce();
  expect(router.push).not.toHaveBeenCalled();
  const reopened = open();
  search(reopened, "青山");
  await tick();
  key(reopened, "Enter");
  expect(router.push).toHaveBeenCalledExactlyOnceWith(href);
});
