// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ChatPage from "@/app/(workspace)/chat/page";
import { clearAuthSession, saveAuthSession } from "@/lib/auth";

vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));
const ok = (data: unknown) =>
  new Response(JSON.stringify({ code: 0, data }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
const initial = { id: "t1", title: "已有对话", updated_at: "2026-01-01T00:00:00Z" };
const previous = [
  { id: "m1", role: "user", content: "之前的问题" },
  { id: "m2", role: "assistant", content: "已有回答" },
];
const models = {
  profiles: [{ id: "mine", name: "个人配置", model_fast: "small", model_strong: "large" }],
  active_profile_id: "default",
  default_profile: { id: "default", name: "系统默认模型", model_fast: "default-fast" },
};
function stream(...events: [string, unknown][]) {
  return new Response(
    new ReadableStream<Uint8Array>({
      start(controller) {
        const text = events
          .map(([event, data]) => "event: " + event + "\ndata: " + JSON.stringify(data) + "\n\n")
          .join("");
        const bytes = new TextEncoder().encode(text);
        controller.enqueue(bytes.slice(0, 7));
        controller.enqueue(bytes.slice(7));
        controller.close();
      },
    }),
    { status: 200 },
  );
}
function setup(handler?: (url: string, init: RequestInit) => Response | undefined) {
  const user = userEvent.setup();
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const custom = handler?.(url, init);
    if (custom) return custom;
    if (url.endsWith("/chat/threads")) return ok([initial]);
    if (url.includes("/chat/threads/") && url.includes("/messages")) {
      if (init.method === "POST")
        return stream(["delta", { delta: "流式回答" }], ["done", { content: "流式回答完成" }]);
      return ok({ items: previous });
    }
    if (url.includes("/library/documents"))
      return ok({ items: [], total: 0, page: 1, page_size: 100 });
    if (url.includes("/applications/board"))
      return ok({ columns: [{ items: [{ id: "app", title: "后端研发", company: "示例公司" }] }] });
    if (url.endsWith("/settings/models")) return ok(models);
    throw new Error(url);
  });
  vi.stubGlobal("fetch", fetchMock);
  render(<ChatPage />);
  return { user, fetchMock };
}
beforeEach(() =>
  saveAuthSession({
    access_token: "access",
    refresh_token: "refresh",
    user: { id: "u1", email: "lin@example.com", name: "林知远" },
  }),
);
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  clearAuthSession();
});

describe("求职助手", () => {
  it("显示右侧昵称气泡并渲染完整 SSE 回复", async () => {
    const { user } = setup();
    expect(await screen.findByText("林知远")).toBeVisible();
    expect(screen.getByText("之前的问题").closest("div.ml-auto")).toBeInTheDocument();
    const input = screen.getByPlaceholderText(/描述你的问题/);
    await user.type(input, "讲讲 Redis");
    await user.click(screen.getByRole("button", { name: "发送" }));
    expect(await screen.findByText("流式回答完成")).toBeVisible();
    expect(input).toHaveValue("");
  });
  it("指定文档后限定检索范围，按当前模型请求，将原文引到引用片段", async () => {
    const submitted = vi.fn();
    const { user } = setup((url, init) => {
      if (url.includes("/library/documents?"))
        return ok({
          items: [
            { id: "doc", title: "架构笔记", parse_status: "indexed", visibility: "private" },
            { id: "pending", title: "新资料", parse_status: "pending" },
          ],
          total: 2,
          page: 1,
          page_size: 10,
        });
      if (init.method === "POST") {
        submitted(JSON.parse(String(init.body)));
        return stream(
          ["delta", { content: "使用 **互斥**" }],
          ["delta", { content: " 确保一致。" }],
          [
            "citation",
            {
              index: 1,
              document_id: "doc",
              source_type: "library_doc",
              title: "架构笔记",
              chunk_id: "chunk",
              quote: "通过唯一令牌解锁",
              source_available: true,
            },
          ],
          ["done", { message_id: "response" }],
        );
      }
    });
    await screen.findByText("已有回答");
    await user.selectOptions(screen.getByRole("combobox", { name: "模型配置" }), "mine");
    await user.selectOptions(screen.getByRole("combobox", { name: "模型选择" }), "strong");
    await user.click(screen.getByLabelText("自动检索"));
    await user.click(screen.getByRole("button", { name: "引用资料" }));
    expect(await screen.findByRole("checkbox", { name: /新资料/ })).toBeDisabled();
    await user.click(screen.getByRole("checkbox", { name: /架构笔记/ }));
    await user.click(screen.getByText("确认选择"));
    expect(screen.getByLabelText("自动检索")).toBeDisabled();
    await user.type(
      screen.getByRole("textbox", { name: "描述你的问题" }),
      "如何防止重复提交？{Enter}",
    );
    expect((await screen.findByText("互斥")).tagName).toBe("STRONG");
    expect(submitted).toHaveBeenCalledWith({
      content: "如何防止重复提交？",
      profile_id: "mine",
      model: "strong",
      auto_retrieve: false,
      referenced_doc_ids: ["doc"],
    });
    await user.click(screen.getByText(/\[1\] 架构笔记/));
    expect(screen.getByText("通过唯一令牌解锁")).toBeVisible();
    expect(screen.getByRole("link", { name: "定位原文" })).toHaveAttribute(
      "href",
      "/library?document_id=doc&chunk_id=chunk",
    );
  });
  it("按游标向前加载，并在关联岗位的新对话间保留各自草稿", async () => {
    const create = vi.fn();
    const { user } = setup((url, init) => {
      if (url.endsWith("/chat/threads") && init.method === "POST") {
        create(JSON.parse(String(init.body)));
        return ok({
          thread: { ...initial, id: "new", title: "准备面试", context_application_id: "app" },
          suggestions: ["结合目标岗位出题"],
        });
      }
      if (url.includes("before_id=m1"))
        return ok({ items: [{ id: "older", role: "assistant", content: "更早的回答" }] });
      if (url.includes("/messages?")) return ok({ items: previous, next_before_id: "m1" });
    });
    await user.click(await screen.findByText("加载更早的消息"));
    expect(await screen.findByText("更早的回答")).toBeVisible();
    const input = screen.getByRole("textbox", { name: "描述你的问题" });
    await user.type(input, "原来的草稿");
    await user.click(
      within(screen.getByRole("complementary")).getByRole("button", { name: "新对话" }),
    );
    await user.type(screen.getByLabelText(/对话标题/), "准备面试");
    await user.selectOptions(screen.getByLabelText("关联投递"), "app");
    await user.click(screen.getByText("创建对话"));
    await user.click(await screen.findByText("结合目标岗位出题"));
    expect(input).toHaveValue("结合目标岗位出题");
    expect(create).toHaveBeenCalledWith({ title: "准备面试", context_application_id: "app" });
    await user.click(within(screen.getByRole("complementary")).getByText("已有对话"));
    await screen.findByText("已有回答");
    expect(input).toHaveValue("原来的草稿");
  });
  it.each(["error", "eof"])("异常回复 %s 不重复提交，已收内容和草稿可以恢复", async (mode) => {
    const { user, fetchMock } = setup((_url, init) => {
      if (init.method === "POST")
        return mode === "error"
          ? stream(["delta", { content: "先看日志" }], ["error", { message: "模型未完成回答" }])
          : stream(["delta", { content: "先看日志" }]);
    });
    await screen.findByText("已有回答");
    const input = screen.getByRole("textbox", { name: "描述你的问题" });
    await user.click(screen.getByLabelText("自动检索"));
    await user.type(input, "排查故障{Enter}");
    expect(await screen.findByText("回答未完成")).toBeVisible();
    expect(screen.getByText("先看日志")).toBeVisible();
    expect(input).toHaveValue("排查故障");
    await user.click(screen.getByRole("button", { name: "同步记录" }));
    await waitFor(() => expect(screen.queryByText("回答未完成")).toBeNull());
    expect(input).toHaveValue("排查故障");
    const posts = fetchMock.mock.calls.filter(([, init]) => init?.method === "POST");
    expect(posts).toHaveLength(1);
    expect(JSON.parse(String(posts[0][1]?.body)).auto_retrieve).toBe(true);
  });
  it("停止生成会中断请求，不丢失可编辑的问题", async () => {
    const abort = vi.fn();
    const { user } = setup((_url, init) => {
      if (init.method === "POST")
        return new Response(
          new ReadableStream({
            start(controller) {
              init.signal?.addEventListener("abort", () => {
                abort();
                controller.error(new DOMException("Abort", "AbortError"));
              });
            },
          }),
        );
    });
    await screen.findByText("已有回答");
    const input = screen.getByRole("textbox", { name: "描述你的问题" });
    await user.type(input, "想换一种问法{Enter}");
    await user.click(await screen.findByRole("button", { name: "停止生成" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("已停止生成");
    expect(abort).toHaveBeenCalledTimes(1);
    expect(input).toHaveValue("想换一种问法");
    expect(input).toBeEnabled();
  });
});

it("空账户发送第一条问题时自动创建对话，找题指令需要主动选择", async () => {
  const create = vi.fn(),
    send = vi.fn();
  const { user } = setup((url, init) => {
    if (url.endsWith("/threads")) {
      if (init.method !== "POST") return ok([]);
      create(JSON.parse(String(init.body)));
      return ok({ thread: { ...initial, id: "first", title: "新对话" }, suggestions: [] });
    }
    if (url.endsWith("/first/messages")) {
      send(JSON.parse(String(init.body)));
      return stream(["delta", { content: "第一道题" }], ["done", { message_id: "a" }]);
    }
  });
  await screen.findByText("今天想准备什么？");
  await user.click(screen.getByRole("button", { name: "找题指令" }));
  await user.click(screen.getByText("/联网找题"));
  expect(create).not.toHaveBeenCalled();
  expect(screen.getByText(/请勿填写个人信息/)).toBeVisible();
  await user.type(screen.getByRole("textbox", { name: "描述你的问题" }), "后端研发{Enter}");
  expect(await screen.findByText("第一道题")).toBeVisible();
  expect(create).toHaveBeenCalledWith({ title: null, context_application_id: null });
  expect(send).toHaveBeenCalledWith(
    expect.objectContaining({
      content: "/联网找题 后端研发",
      auto_retrieve: false,
      referenced_doc_ids: [],
    }),
  );
});

it("历史引用失效时保留原始摘录，不显示错误的跳转链接", async () => {
  const { user } = setup((url) => {
    if (url.includes("/messages?"))
      return ok({
        items: [
          {
            ...previous[1],
            citations_json: [
              {
                document_id: "removed",
                chunk_id: "c",
                quote: "保留的文字",
                title: "旧笔记",
                source_available: false,
              },
            ],
          },
        ],
      });
  });
  await user.click(await screen.findByText(/旧笔记/));
  expect(screen.getByText("保留的文字")).toBeVisible();
  expect(screen.queryByRole("link", { name: "定位原文" })).toBeNull();
});
