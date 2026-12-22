// @vitest-environment jsdom
import React from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { canLeavePage } from "@/components/shell/useLeaveGuard";
import { clearAuthSession, saveAuthSession } from "@/lib/auth";
import QuestionBankPage from "@/app/(workspace)/question-bank/page";

import Interviews from "@/app/(workspace)/interviews/page";
import Session from "@/app/(workspace)/interviews/[sessionId]/page";
import InterviewReport from "@/app/(workspace)/interviews/[sessionId]/report/page";
import ReviewsPage from "@/app/(workspace)/reviews/page";
import UploadPage from "@/app/(workspace)/reviews/upload/page";

const nav = vi.hoisted(() => ({
  params: new URLSearchParams(), push: vi.fn(), replace: vi.fn(), sessionId: "abc",
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.params,
  useRouter: () => nav,
  useParams: () => ({ sessionId: nav.sessionId }),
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
  nav.sessionId = "abc";
  clearAuthSession();
});

describe("面试题库", () => {
  it("键盘切换保留专项链接，个人题库区分筛选为空和首次访问", async () => {
    const user = userEvent.setup();
    nav.params = new URLSearchParams("focus=redis.persistence&tab=discover");
    vi.stubGlobal("fetch", async () => ok({ items: [], total: 0, page: 1, page_size: 12 }));
    const view = render(<QuestionBankPage />);
    screen.getByRole("tab", { name: "按岗位找题" }).focus();
    await user.keyboard("{End}");
    expect(screen.getByRole("tab", { name: "个人题库" })).toHaveFocus();
    expect(nav.push).toHaveBeenCalledWith(
      "/question-bank?focus=redis.persistence&tab=personal", { scroll: false },
    );
    nav.params.set("tab", "personal");
    view.rerender(<QuestionBankPage />);
    expect(await screen.findByText(/这里还没有题目/)).toBeVisible();
    await user.selectOptions(screen.getByLabelText("评价筛选"), "shared");
    expect(await screen.findByText("当前筛选下没有题目。")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "清除筛选" }));
    expect(await screen.findByText(/这里还没有题目/)).toBeVisible();
    screen.getByRole("tab", { name: "个人题库" }).focus();
    await user.keyboard("{ArrowRight}");
    expect(nav.push).toHaveBeenLastCalledWith("/question-bank?focus=redis.persistence", { scroll: false });
  });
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
          items: [
            { source_id: "q", source_type: "web", question_text: "解释设备同步", title: "原文" },
          ],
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
  it("贡献只发送确认时所见的题目、来源和评价，撤回无需快照", async () => {
    const user = userEvent.setup();
    const displayed = {
      question_text: "如何同步设备？", url: "https://example.org/device", feedback: "useful",
    };
    const writes: unknown[] = [];
    vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
      if (init?.method === "PUT" && path.endsWith("/candidates/q/contribution")) {
        const body = JSON.parse(String(init.body));
        writes.push(body);
        return ok({ shared: body.enabled });
      }
      return ok({
        items: [{ source_id: "q", title: "原文", ...displayed, shared: writes.length === 1 }],
        total: 1, page: 1, page_size: 10,
      });
    });
    nav.params.set("tab", "personal");
    render(<QuestionBankPage />);
    await user.click(await screen.findByText("贡献到审核池"));
    await user.click(screen.getByText("保留私有"));
    expect(writes).toEqual([]);
    await user.click(screen.getByText("贡献到审核池"));
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent(displayed.question_text);
    expect(dialog).toHaveTextContent("example.org");
    expect(dialog).toHaveTextContent("有用");
    await user.click(screen.getByText("确认贡献"));
    await user.click(await screen.findByText("撤回贡献"));
    await screen.findByText("贡献到审核池");
    expect(writes).toEqual([{ enabled: true, displayed }, { enabled: false }]);
  });
  it("其他标签页更改评价后，刷新个人题库并重新确认才会贡献新内容", async () => {
    const user = userEvent.setup();
    const old = { question_text: "原题", url: "https://old.example.org/q", feedback: "useful" };
    const latest = { question_text: "新题", url: "https://new.example.org/q", feedback: "incorrect" };
    const writes: unknown[] = [];
    vi.stubGlobal("fetch", async (path: string, init?: RequestInit) => {
      if (init?.method === "PUT" && path.endsWith("/candidates/q/contribution")) {
        writes.push(JSON.parse(String(init.body)));
        return writes.length === 1
          ? Response.json({ code: 40901, message: "题目、来源或评价已变化，请重新查题并确认评价" }, { status: 409 })
          : ok({ shared: true });
      }
      return ok({
        items: [{ source_id: "q", title: "原文", ...(writes.length ? latest : old), shared: writes.length === 2 }],
        total: 1, page: 1, page_size: 10,
      });
    });
    nav.params.set("tab", "personal");
    render(<QuestionBankPage />);
    await user.click(await screen.findByText("贡献到审核池"));
    await user.click(screen.getByText("确认贡献"));
    expect(await screen.findByRole("alert")).toHaveTextContent("题目、来源或评价已变化");
    expect(screen.queryByText("确认贡献")).toBeNull();
    await user.click(screen.getByText("刷新个人题库"));
    await user.click(await screen.findByText("贡献到审核池"));
    expect(writes).toEqual([{ enabled: true, displayed: old }]);
    const dialog = screen.getByRole("dialog");
    expect(dialog).toHaveTextContent("新题");
    expect(dialog).toHaveTextContent("new.example.org");
    expect(dialog).toHaveTextContent("有误");
    await user.click(screen.getByText("确认贡献"));
    await screen.findByText("撤回贡献");
    expect(writes).toEqual([{ enabled: true, displayed: old }, { enabled: true, displayed: latest }]);
  });
});

describe("模拟面试", () => {
  const example = {
    id: "example",
    status: "completed",
    is_demo: true,
    interview_type: "tech_1",
    session_kind: "mock_interview",
    total_score: 83,
  };
  it("只有示例时不将预置报告描述为最近练习", async () => {
    vi.stubGlobal("fetch", async (url: string) =>
      ok(
        url.endsWith("/board")
          ? { columns: [] }
          : {
              sessions: [example],
              memory_summary: { assessed_topics: 0, mastered_topics: 0, gap_topics: 0 },
              issues: [],
            },
      ),
    );
    render(<Interviews />);
    expect(await screen.findByRole("heading", { name: "练习示例" })).toBeVisible();
    expect(screen.getByRole("link", { name: "示例报告" })).toHaveAttribute(
      "href",
      "/interviews/example/report",
    );
    expect(screen.queryByText("最近练习")).toBeNull();
  });
  it("记录里的示例和本人面试分别计数，并能各自打开报告", async () => {
    nav.params.set("tab", "history");
    vi.stubGlobal("fetch", async () =>
      ok({ items: [example, { ...example, id: "mine", is_demo: false }] }),
    );
    render(<Interviews />);
    expect(await screen.findByText("1 场 · 另有 1 份示例")).toBeVisible();
    expect(screen.getByRole("link", { name: "示例报告" })).toHaveAttribute(
      "href",
      "/interviews/example/report",
    );
    expect(screen.getByRole("link", { name: "查看报告" })).toHaveAttribute(
      "href",
      "/interviews/mine/report",
    );
  });
  it.each(["voice", "text"])("从考点进入，关联投递并提交单题练习，仅语音请求首题预连接 %s", async (mode) => {
    const user = userEvent.setup();
    nav.params.set("focus", "beh.conflict");
    nav.params.set("application_id", "application");
    const create = vi.fn();
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/board"))
        return ok({
          columns: [{ items: [{ id: "application", company: "测试公司", title: "工程师" }] }],
        });
      if (url.endsWith("/sessions")) {
        create(JSON.parse(String(init?.body)));
        return ok({ session: { id: "new" } });
      }
      return ok({
        sessions: [],
        memory_summary: { assessed_topics: 0, mastered_topics: 0, gap_topics: 0 },
        issues: [],
      });
    });
    render(<Interviews />);
    await screen.findByRole("option", { name: /测试公司/ });
    if (mode === "voice") await user.click(screen.getByRole("button", { name: "语音面试" }));
    await user.click(screen.getByRole("button", { name: "开始模拟面试" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/interviews/new"));
    expect(create).toHaveBeenCalledOnce();
    expect(create).toHaveBeenCalledWith({
      focus_topic_keys: ["beh.conflict"],
      interview_type: "hr",
      role_category: "behavior",
      total_questions: 1,
      application_id: "application",
      mode,
      ...(mode === "voice" && { prepare_read_aloud: true }),
      days_until_interview: null,
    });
  });
  it.each([true, false])("语音面试仅在自动读题开启时允许预连接 %s", async (autoRead) => {
    const user = userEvent.setup();
    const sent = vi.fn();
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/settings/speech")) return ok({ qwen_read_aloud: false });
      if (url.endsWith("/answer")) {
        sent(JSON.parse(String(init?.body)));
        return new Response("event: done\ndata: {}\n\n");
      }
      return ok({
        session: { status: "active", interview_type: "tech_1", blueprint: { mode: "voice" } },
        current_turn_id: sent.mock.calls.length ? null : "first",
        turns: [{
          id: "first", turn_index: 1, status: "active", topic_key: "beh.conflict",
          question_text: "你如何化解冲突？", followups: [],
        }],
      });
    });
    render(<Session />);
    const toggle = await screen.findByLabelText("自动读题");
    if (!autoRead) await user.click(toggle);
    await user.type(screen.getByRole("textbox", { name: "你的回答" }), "分批发布");
    await user.click(screen.getByRole("button", { name: "提交回答" }));
    await screen.findByRole("button", { name: "结束面试并生成报告" });
    expect(sent).toHaveBeenCalledWith({
      answer_text: "分批发布",
      expected_followup_index: 0,
      ...(autoRead && { prepare_read_aloud: true }),
    });
  });
  it("连续语音追问、切题和收尾直接使用确认结果，不重复加载会话或语音偏好", async () => {
    const user = userEvent.setup();
    const reads: string[] = [];
    const writes: unknown[] = [];
    const event = (name: string, data: object) =>
      "event: " + name + "\ndata: " + JSON.stringify(data) + "\n\n";
    const next = "刚才你提到了订单。怎么避免重复提交？";
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/answer")) {
        writes.push(JSON.parse(String(init?.body)));
        const i = writes.length;
        const ack = { current_turn_id: i === 1 ? "a" : i === 2 ? "b" : null, session_complete: i === 3 };
        const result = i === 1
          ? event("followup", { ...ack, event: "followup", turn_id: "a", followup_index: 1, question_text: "结果怎样？" })
          : event("turn_complete", {
              ...ack, event: "turn_complete", turn_id: i === 2 ? "a" : "b",
              score: 80, evaluation: {}, next_question: i === 2 ? next : null,
            });
        return new Response(result +
          (i === 2 ? event("question", { turn_id: "b", question_text: next }) : "") +
          event("done", ack));
      }
      reads.push(url);
      if (url.endsWith("/settings/speech")) return ok({ qwen_read_aloud: false });
      return ok({
        session: { status: "active", interview_type: "tech_1", blueprint: { mode: "voice" } },
        current_turn_id: "a",
        turns: ["a", "b"].map((id, index) => ({
          id, turn_index: index + 1, status: "active", topic_key: "beh.conflict",
          question_text: index ? "原题" : "介绍一下项目", followups: [],
        })),
      });
    });
    render(<Session />);
    async function answer(text: string) {
      await user.type(await screen.findByRole("textbox", { name: "你的回答" }), text);
      await user.click(screen.getByRole("button", { name: "提交回答" }));
    }
    await answer("订单服务");
    await screen.findByText("结果怎样？");
    expect(screen.getByText("订单服务")).toBeInTheDocument();
    expect(screen.queryByText("查看上一轮草稿")).toBeNull();
    await answer("减少重复下单");
    await screen.findByText(next);
    expect(screen.getByRole("progressbar")).toHaveAttribute("value", "1");
    await answer("使用唯一约束");
    await screen.findByRole("button", { name: "结束面试并生成报告" });
    expect(screen.getByRole("progressbar")).toHaveAttribute("value", "2");
    expect(writes).toEqual([0, 1, 0].map((expected_followup_index) =>
      expect.objectContaining({ expected_followup_index })));
    expect(reads).toEqual([expect.stringMatching(/sessions\/abc$/), expect.stringMatching(/settings\/speech$/)]);
  });
  it.each(["未推进", "题目不一致", "序号不一致", "重复结果"])("语音回执%s时只重新读取进度", async (reason) => {
    const user = userEvent.setup();
    let snapshots = 0;
    let answers = 0;
    vi.stubGlobal("fetch", async (url: string) => {
      if (url.endsWith("/settings/speech")) return ok({ qwen_read_aloud: false });
      if (url.endsWith("/answer")) {
        answers++;
        const ack = { current_turn_id: "a", session_complete: false };
        const result = { ...ack, event: "followup", turn_id: "a", question_text: "错误追问",
          followup_index: reason === "序号不一致" ? 2 : 1 };
        const block = "event: followup\ndata: " + JSON.stringify(result) + "\n\n";
        if (reason === "题目不一致" || reason === "未推进") ack.current_turn_id = "b";
        return new Response(block.repeat(reason === "重复结果" ? 2 : 1) +
          "event: done\ndata: " + JSON.stringify(ack) + "\n\n");
      }
      snapshots++;
      return ok({
        session: { status: "active", interview_type: "tech_1", blueprint: { mode: "voice" } },
        current_turn_id: "a",
        turns: [{ id: "a", turn_index: 1, status: "active", topic_key: "beh.conflict",
          question_text: "问题", followups: snapshots === 1 || reason === "未推进" ? [] : [{ question: "最新追问" }] }],
      });
    });
    render(<Session />);
    await user.type(await screen.findByRole("textbox", { name: "你的回答" }), "提交一次");
    await user.click(screen.getByRole("button", { name: "提交回答" }));
    if (reason === "未推进") {
      expect(await screen.findByRole("textbox", { name: "你的回答" })).toHaveValue("提交一次");
    } else {
      await screen.findByText("最新追问");
    }
    expect(snapshots).toBe(2);
    expect(answers).toBe(1);
  });
  it.each([true, false])("切换输入方式后按当前模式作答，初始语音为 %s", async (initialVoice) => {
    const user = userEvent.setup();
    const sent = vi.fn();
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/settings/speech")) return ok({ qwen_read_aloud: false });
      if (url.endsWith("/answer")) {
        sent(JSON.parse(String(init?.body)));
        return new Response("event: done\ndata: {}\n\n");
      }
      return ok({
        session: {
          status: "active", interview_type: "tech_1",
          blueprint: { mode: initialVoice ? "voice" : "text" },
        },
        current_turn_id: sent.mock.calls.length ? null : "first",
        turns: [{
          id: "first", turn_index: 1, status: "active", topic_key: "beh.conflict",
          question_text: "你如何化解冲突？", followups: [],
        }],
      });
    });
    render(<Session />);
    await user.click(await screen.findByRole("button", { name: initialVoice ? "切换文字" : "切换语音" }));
    await user.type(screen.getByRole("textbox", { name: "你的回答" }), "确认目标");
    await user.click(screen.getByRole("button", { name: "提交回答" }));
    await screen.findByRole("button", { name: "结束面试并生成报告" });
    expect(sent).toHaveBeenCalledWith({
      answer_text: "确认目标",
      expected_followup_index: 0,
      interaction_mode: initialVoice ? "text" : "voice",
      ...(!initialVoice && { prepare_read_aloud: true }),
    });
  });
  it("按当前追问序号作答，收到 SSE 完成事件后结算", async () => {
    const user = userEvent.setup();
    const answers: unknown[] = [];
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/turns/first/answer")) {
        answers.push(JSON.parse(String(init?.body)));
        return new Response("event: done\ndata: {}\n\n");
      }
      if (url.endsWith("/finish")) return ok({ report: {} });
      return ok({
        session: { status: "active", interview_type: "tech_1" },
        current_turn_id: answers.length ? null : "first",
        turns: [
          {
            id: "first",
            turn_index: 1,
            status: answers.length ? "completed" : "active",
            topic_key: "beh.conflict",
            question_text: "你如何化解冲突？",
            followups: [{ question: "结果如何？" }],
            answer_text: "我组织了讨论。",
          },
        ],
      });
    });
    render(<Session />);
    await screen.findByText("结果如何？");
    await user.type(screen.getByRole("textbox", { name: "你的回答" }), "双方同意分批发布");
    await user.click(screen.getByRole("button", { name: "提交回答" }));
    await user.click(await screen.findByRole("button", { name: "结束面试并生成报告" }));
    expect(answers).toEqual([{ expected_followup_index: 1, answer_text: "双方同意分批发布" }]);
    await waitFor(() => expect(nav.replace).toHaveBeenCalledWith("/interviews/abc/report"));
  });
  it("评分超时保留草稿，不自动重试或重放", async () => {
    const user = userEvent.setup();
    const calls: string[] = [];
    vi.stubGlobal("fetch", async (url: string) => {
      calls.push(url);
      if (url.endsWith("/answer")) {
        return Response.json({ code: 50303, message: "本题未提交，请稍后重试。" }, { status: 503 });
      }
      return ok({
        session: { status: "active", interview_type: "tech_1" },
        current_turn_id: "first",
        turns: [{
          id: "first", turn_index: 1, status: "active", topic_key: "beh.conflict",
          question_text: "你如何化解冲突？", followups: [],
        }],
      });
    });
    render(<Session />);
    const draft = await screen.findByRole("textbox", { name: "你的回答" });
    await user.type(draft, "先厘清目标");
    await user.click(screen.getByRole("button", { name: "提交回答" }));
    expect(await screen.findByText("本题未提交，请稍后重试。")).toBeVisible();
    const confirm = vi.fn().mockReturnValue(false);
    vi.stubGlobal("confirm", confirm);
    expect(canLeavePage()).toBe(false);
    expect(confirm).toHaveBeenCalledOnce();
    expect(draft).toHaveValue("先厘清目标");
    await user.clear(draft);
    expect(canLeavePage()).toBe(true);
    expect(confirm).toHaveBeenCalledOnce();
    expect(draft).toBeEnabled();
    expect(calls).toHaveLength(2);
  });
  it.each([true, false])("提交回执中断时只核对进度，服务端已推进为 %s", async (advanced) => {
    const user = userEvent.setup();
    let submits = 0;
    vi.stubGlobal("fetch", async (url: string) => {
      if (url.endsWith("/answer")) {
        submits += 1;
        return new Response("event: followup\ndata: {}\n\n");
      }
      return ok({
        session: { status: "active", interview_type: "tech_1" },
        current_turn_id: "first",
        turns: [{
          id: "first", turn_index: 1, status: "active", topic_key: "beh.conflict",
          question_text: "你怎么找到瓶颈？",
          followups: advanced && submits ? [{ question: "你怎样验证改进？" }] : [],
        }],
      });
    });
    render(<Session />);
    await user.type(await screen.findByRole("textbox", { name: "你的回答" }), "分析执行计划");
    await user.click(screen.getByRole("button", { name: "提交回答" }));
    await screen.findByText(/已重新读取面试进度/);
    expect(submits).toBe(1);
    expect(screen.getByRole("textbox", { name: "你的回答" })).toHaveValue(
      advanced ? "" : "分析执行计划",
    );
    if (advanced) {
      expect(screen.getByText("你怎样验证改进？")).toBeVisible();
      await user.click(screen.getByText("查看上一轮草稿"));
      expect(screen.getByText("分析执行计划")).toBeVisible();
    }
  });
  it.each(["账号", "面试场次"])(
    "409 后仍在原题，重试读取追问时保留旧稿，切换%s后清空",
    async (scope) => {
      const user = userEvent.setup();
      function signIn(id: string) {
        saveAuthSession({
          access_token: "access", refresh_token: "refresh",
          user: { id, name: id, email: id + "@example.com" },
        });
      }
      signIn("one");
      const methods: string[] = [];
      const conflict = "本题正在评分，请稍后刷新进度";
      let reads = 0;
      vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
        methods.push(init?.method ?? "GET");
        if (url.endsWith("/answer")) {
          return Response.json({ code: 40901, message: conflict }, { status: 409 });
        }
        reads += 1;
        const advanced = reads >= 3;
        return ok({
          session: { id: nav.sessionId, status: "active", interview_type: "tech_1" },
          current_turn_id: "first",
          turns: [{
            id: "first", turn_index: 1, status: "active", topic_key: "beh.conflict",
            question_text: "你怎么找到瓶颈？",
            followups: advanced ? [{ question: "你怎样验证改进？" }] : [],
            answer_text: advanced ? "检查慢查询" : null,
          }],
        });
      });
      const { rerender } = render(<Session />);
      const answer = () => screen.getByRole("textbox", { name: "你的回答" });
      await screen.findByText("你怎么找到瓶颈？");
      await user.type(answer(), "分析执行计划");
      await user.click(screen.getByRole("button", { name: "提交回答" }));
      expect(await screen.findByText(conflict)).toBeVisible();
      expect(answer()).toHaveValue("分析执行计划");
      expect(screen.queryByText("查看上一轮草稿")).toBeNull();

      await user.click(screen.getByRole("button", { name: "重试" }));
      expect(await screen.findByText("你怎样验证改进？")).toBeVisible();
      expect(screen.queryByText(conflict)).toBeNull();
      expect(answer()).toHaveValue("");
      expect(screen.getByText("查看上一轮草稿")).toBeVisible();
      await user.type(answer(), "比较耗时");
      await user.click(screen.getByText("查看上一轮草稿"));
      expect(screen.getByText("分析执行计划")).toBeVisible();
      expect(answer()).toHaveValue("比较耗时");
      expect(methods).toEqual(["GET", "POST", "GET", "GET"]);

      if (scope === "账号") signIn("two");
      else nav.sessionId = "other";
      rerender(<Session />);
      expect(await screen.findByRole("textbox", { name: "你的回答" })).toHaveValue("");
      expect(screen.queryByText("查看上一轮草稿")).toBeNull();
      expect(screen.queryByText("分析执行计划")).toBeNull();
    },
  );
  it("跳题携带当前追问序号，版本冲突后显示新追问", async () => {
    const user = userEvent.setup();
    const skips: unknown[] = [];
    vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
      if (url.endsWith("/skip")) {
        skips.push(JSON.parse(String(init.body)));
        return Response.json({ code: 40901, message: "题目已更新" }, { status: 409 });
      }
      return ok({
        session: { status: "active", interview_type: "tech_1" },
        current_turn_id: "first",
        turns: [{
          id: "first", turn_index: 1, status: "active", topic_key: "beh.conflict",
          question_text: "你做了什么？",
          followups: [{ question: "具体怎么做？" }, ...(skips.length ? [{ question: "如何量化？" }] : [])],
        }],
      });
    });
    render(<Session />);
    await user.click(await screen.findByRole("button", { name: "跳过本题" }));
    await user.click(screen.getByRole("button", { name: "确认跳过" }));
    expect(await screen.findByText("如何量化？")).toBeVisible();
    expect(skips).toEqual([{ expected_followup_index: 1 }]);
  });
  it("复习保留岗位与考点，使用服务端提供的练习参数", async () => {
    const user = userEvent.setup();
    nav.params.set("tab", "review");
    const practice = {
      application_id: "application",
      interview_type: "tech_1",
      total_questions: 1,
      focus_topic_keys: ["db.index"],
    };
    const create = vi.fn();
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/sessions")) {
        create(JSON.parse(String(init?.body)));
        return ok({ session: { id: "again" } });
      }
      return ok({
        items: [
          {
            practice,
            topic_key: "db.index",
            topic_label: "索引优化",
            reasons: ["已到复习时间"],
            due: true,
            mastery_score: 52,
          },
        ],
        total: 1,
        due_count: 1,
      });
    });
    render(<Interviews />);
    await user.click(await screen.findByRole("button", { name: "练一道题" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/interviews/again"));
    expect(create).toHaveBeenCalledWith(practice);
  });
  it("二刷按题目提交并展示前后回答", async () => {
    const user = userEvent.setup();
    nav.params.set("tab", "mistakes");
    const submit = vi.fn();
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/turns/t/retry/start"))
        return ok({ retry_question_text: "索引为何失效？" });
      if (url.endsWith("/turns/t/retry/submit")) {
        submit(JSON.parse(String(init?.body)));
        return ok({
          comparison: {
            retry_score: 86,
            initial_answer: "没有想法",
            retry_answer: "发生隐式转换",
            diff_summary: "能说明原因",
            retry_evaluation: { improvements: ["用执行计划验证"] },
          },
        });
      }
      return ok({
        items: [
          {
            turn_id: "t",
            session_id: "s",
            topic_label: "索引优化",
            question_text: "何时使用索引？",
            status: "pending",
            initial_score: 42,
            improvements: [],
          },
        ],
        counts: { pending: 1, needs_practice: 0, passed: 0 },
        total: 1,
        page: 1,
        page_size: 10,
      });
    });
    render(<Interviews />);
    await user.click(await screen.findByText("二刷这道题"));
    await user.click(screen.getByText("生成二刷题"));
    await user.type(await screen.findByRole("textbox"), "发生隐式转换");
    await user.click(screen.getByText("提交并对比"));
    expect(await screen.findByText("能说明原因")).toBeVisible();
    expect(screen.getByText("没有想法")).toBeVisible();
    expect(screen.getByText("用执行计划验证")).toBeVisible();
    expect(submit).toHaveBeenCalledWith({ answer_text: "发生隐式转换" });
  });
});

const audioReport = {
  session: {
    id: "abc",
    session_kind: "real_audio_review",
    interview_type: "real_audio",
    status: "completed",
  },
  source_reliability: 1,
  post_checklist: { asked_topics: ["db.index"], notes: "面试官问到查询性能" },
  report: {
    overall_score: 71,
    previous_score: 65,
    verdict_label: "可以补充实践依据",
    speech_stats: {
      duration_min: null,
      words_per_min: null,
      followup_count: 1,
      unavailable_reason: "没有计时数据",
    },
    topic_radar: [
      {
        turn_index: 1,
        topic_key: "db.index",
        topic_label: "索引",
        target_score: 65,
        passed: true,
        score: 71,
      },
    ],
    general_abilities: { dimensions: ["分析判断"], current: [null], historical_avg: [65] },
    mastery_trend: [
      { session_id: "old", score: 65, date: "2026-11-10" },
      { session_id: "abc", score: 71, date: "2026-12-01" },
    ],
    turns: [
      {
        turn_index: 1,
        topic_key: "db.index",
        topic_label: "索引",
        question_text: "索引为何失效？",
        answer_text: "字段发生了转换",
        score: 71,
        followups: ["如何验证？"],
        quote_verified: true,
        quote: "发生了转换",
      },
      {
        turn_index: 2,
        topic_key: "db.plan",
        topic_label: "执行计划",
        question_text: "如何看执行计划？",
        answer_text: "查看扫描行数",
        score: 80,
        followups: [],
      },
    ],
    memory_updates: [
      { topic_key: "db.index", topic_label: "索引", delta_text: "从薄弱提升为熟悉" },
    ],
  },
};
describe("面试报告", () => {
  it("面后记录有修改时拦截跳转和刷新，恢复原笔记和考点后解除提醒", async () => {
    const user = userEvent.setup();
    const confirm = vi.fn(() => false);
    vi.stubGlobal("confirm", confirm);
    vi.stubGlobal("fetch", async () => ok({
      ...audioReport,
      post_checklist: { asked_topics: ["db.index", "db.plan", "unclassified"], notes: "原笔记" },
    }));
    render(<InterviewReport />);
    const notes = await screen.findByRole("textbox", { name: "面试补充记录" });
    const save = screen.getByRole("button", { name: "保存面后记录" });
    const canReload = () => window.dispatchEvent(new Event("beforeunload", { cancelable: true }));
    expect(canLeavePage()).toBe(true);
    await user.type(notes, "补充");
    expect(canLeavePage()).toBe(false);
    expect(canReload()).toBe(false);
    expect(notes).toHaveValue("原笔记补充");
    await user.keyboard("{Backspace}{Backspace}");
    expect(canLeavePage()).toBe(true);
    expect(canReload()).toBe(true);
    const index = screen.getByRole("checkbox", { name: "索引" });
    await user.click(index);
    expect(canLeavePage()).toBe(false);
    await user.click(screen.getByRole("link", { name: "返回录音复盘" }));
    expect(confirm).toHaveBeenLastCalledWith(expect.stringContaining("面后记录"));
    expect(index).not.toBeChecked();
    expect(save).toBeEnabled();
    await user.click(index);
    expect(canLeavePage()).toBe(true);
    expect(save).toBeDisabled();
    expect(screen.getByText("已保存")).toBeVisible();
    expect(confirm).toHaveBeenCalledTimes(3);
  });
  it("保存中不重复提交，失败保留草稿和离开提醒，重试成功后按新记录判断", async () => {
    const user = userEvent.setup();
    let finish!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => { finish = resolve; });
    const save = vi.fn().mockReturnValueOnce(pending).mockResolvedValueOnce(ok({}));
    vi.stubGlobal("confirm", () => false);
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) =>
      url.endsWith("/post-checklist") ? save(JSON.parse(String(init?.body))) : ok(audioReport),
    );
    render(<InterviewReport />);
    const notes = await screen.findByRole("textbox", { name: "面试补充记录" });
    const plan = screen.getByRole("checkbox", { name: "执行计划" });
    await user.clear(notes);
    await user.type(notes, "查看执行计划 ");
    await user.click(plan);
    await user.dblClick(screen.getByRole("button", { name: "保存面后记录" }));
    expect(save).toHaveBeenCalledOnce();
    expect(notes).toBeDisabled();
    expect(plan).toBeDisabled();
    expect(canLeavePage()).toBe(false);
    finish(Response.json({ message: "面后记录保存失败" }, { status: 503 }));
    expect(await screen.findByRole("alert")).toHaveTextContent("面后记录保存失败");
    expect(notes).toHaveValue("查看执行计划 ");
    expect(plan).toBeChecked();
    expect(canLeavePage()).toBe(false);
    await user.click(screen.getByRole("button", { name: "保存面后记录" }));
    expect(await screen.findByText("已保存")).toBeVisible();
    expect(save).toHaveBeenCalledTimes(2);
    expect(save).toHaveBeenLastCalledWith({
      asked_topics: ["db.index", "db.plan"], notes: "查看执行计划",
    });
    expect(canLeavePage()).toBe(true);
    await user.click(plan);
    expect(canLeavePage()).toBe(false);
    await user.click(plan);
    expect(canLeavePage()).toBe(true);
  });
  it("只提交词表内的考点，支持手动补充未识别的问题", async () => {
    const user = userEvent.setup();
    const save = vi.fn();
    vi.stubGlobal("confirm", () => false);
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/post-checklist")) {
        save(JSON.parse(String(init?.body)));
        return ok({});
      }
      return ok({
        ...audioReport,
        checklist_topics: { "spring.ioc": "控制反转" },
        post_checklist: null,
        report: {
          ...audioReport.report,
          turns: [{ ...audioReport.report.turns[0], topic_key: "unclassified", topic_label: "未知" }],
        },
      });
    });
    render(<InterviewReport />);
    const select = await screen.findByRole("combobox", { name: /补充考点/ });
    expect(screen.queryByRole("checkbox", { name: "未知" })).toBeNull();
    expect(canLeavePage()).toBe(true);
    const notes = screen.getByRole("textbox", { name: "面试补充记录" });
    await user.type(notes, "仅记录追问");
    expect(screen.getByText("保存面后记录")).toBeDisabled();
    expect(canLeavePage()).toBe(false);
    await user.clear(notes);
    expect(canLeavePage()).toBe(true);
    expect(screen.queryByText("已保存")).toBeNull();
    await user.selectOptions(select, "spring.ioc");
    expect(canLeavePage()).toBe(false);
    await user.click(screen.getByText("保存面后记录"));
    await waitFor(() => expect(save).toHaveBeenCalledWith({asked_topics:["spring.ioc"], notes:""}));
    expect(await screen.findByText("已保存")).toBeVisible();
    expect(canLeavePage()).toBe(true);
  });
  it.each([true, false])("跳过和估分不作为正式低分，全部跳过为 %s", async (allSkipped) => {
    const user = userEvent.setup();
    vi.stubGlobal("fetch", async () => ok({
      ...audioReport,
      session: { ...audioReport.session, session_kind: "mock" },
      report: {
        ...audioReport.report,
        answered_count: allSkipped ? 0 : 1,
        turns: [
          { ...audioReport.report.turns[0], skipped: true, score: 0 },
          { ...audioReport.report.turns[1], skipped: allSkipped, provisional: !allSkipped, score: 34 },
        ],
      },
    }));
    render(<InterviewReport />);
    expect(await screen.findByText(allSkipped ? "未作答" : "估分 34 分")).toBeVisible();
    expect(screen.queryByText(/较上次/)).toBeNull();
    expect(screen.queryByText("0 分")).toBeNull();
    await user.click(screen.getByText("仅看低于 75 分"));
    expect(screen.queryByText("索引为何失效？")).toBeNull();
    expect(screen.queryByText("如何看执行计划？")).toBeNull();
  });
  it("按考点定位，保留真实追问和空值，面后清单用考点键提交", async () => {
    const user = userEvent.setup();
    const save = vi.fn();
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/post-checklist")) {
        save(JSON.parse(String(init?.body)));
        return ok({});
      }
      return ok(audioReport);
    });
    render(<InterviewReport />);
    expect(await screen.findByText("没有计时数据")).toBeVisible();
    expect(screen.queryByText(/0 字\/分/)).toBeNull();
    expect(screen.getByText("从薄弱提升为熟悉")).toBeVisible();
    await user.click(screen.getByRole("button", { name: /索引 71/ }));
    expect(await screen.findByText(/如何验证/)).toBeVisible();
    expect(screen.getByText("发生了转换")).toBeVisible();
    await user.click(screen.getByText("仅看低于 75 分"));
    expect(screen.queryByText("如何看执行计划？")).toBeNull();
    await user.click(screen.getByText("掌握趋势"));
    await user.click(screen.getByText("查看 2 场记录"));
    expect(screen.getByRole("link", { name: /2026-11-10/ })).toHaveAttribute(
      "href",
      "/interviews/old/report",
    );
    expect(screen.getByRole("checkbox", { name: "索引" })).toBeChecked();
    await user.click(screen.getByRole("checkbox", { name: "执行计划" }));
    await user.click(screen.getByText("保存面后记录"));
    await waitFor(() =>
      expect(save).toHaveBeenCalledWith({
        asked_topics: ["db.index", "db.plan"],
        notes: "面试官问到查询性能",
      }),
    );
  });
  it("演示数据不提供写入真实记忆的面后清单", async () => {
    vi.stubGlobal("fetch", async () =>
      ok({
        ...audioReport,
        source_reliability: 0,
        report: { ...audioReport.report, is_demo: true },
      }),
    );
    render(<InterviewReport />);
    expect(await screen.findByText(/演示转写/)).toBeVisible();
    expect(screen.queryByText("保存面后记录")).toBeNull();
  });
});

describe("录音复盘", () => {
  it("选择录音后等待确认，投递随 multipart 上传，进度读取失败可以继续查询", async () => {
    const user = userEvent.setup();
    const forms: FormData[] = [];
    let polls = 0;
    vi.stubGlobal("fetch", async (url: string, init?: RequestInit) => {
      if (url.endsWith("/applications/board"))
        return ok({ columns: [{ items: [{ id: "a", company: "公司甲", title: "研发" }] }] });
      if (url.endsWith("/interviews/sessions"))
        return ok({
          items: [
            {
              session_kind: "real_audio_review",
              id: "previous",
              status: "completed",
              total_score: 80,
            },
            { session_kind: "real_audio_review", id: "demo", status: "completed", is_demo: true },
            { session_kind: "mock_interview", id: "mock", status: "completed", total_score: 90 },
          ],
        });
      if (url.endsWith("/reviews/upload-audio")) {
        forms.push(init?.body as FormData);
        return ok({ job_id: "job", session_id: "current" });
      }
      if (url.endsWith("/jobs/job")) {
        polls++;
        if (polls === 1)
          return new Response(JSON.stringify({ message: "连接中断" }), { status: 503 });
        return ok({ status: "completed", progress: 100, result: { session_id: "current" } });
      }
      throw new Error(url);
    });
    render(<UploadPage />);
    expect(await screen.findByRole("link", { name: "查看报告" })).toHaveAttribute(
      "href",
      "/interviews/previous/report",
    );
    expect(screen.queryByText(/综合得分 90/)).toBeNull();
    expect(screen.getByRole("link", { name: "示例报告" })).toHaveAttribute(
      "href",
      "/interviews/demo/report",
    );
    await user.selectOptions(screen.getByRole("combobox"), "a");
    await user.upload(
      screen.getByLabelText("选择录音"),
      new File(["abc"], "面试.WAV", { type: "audio/wav" }),
    );
    expect(forms).toHaveLength(0);
    await user.click(screen.getByText("开始复盘"));
    expect(await screen.findByText("连接中断")).toBeVisible();
    await user.click(screen.getByText("重试"));
    expect(await screen.findByRole("link", { name: "查看复盘报告" })).toHaveAttribute(
      "href",
      "/interviews/current/report",
    );
    expect(forms).toHaveLength(1);
    expect(forms[0].get("application_id")).toBe("a");
    expect((forms[0].get("file") as File).name).toBe("面试.WAV");
  });
  it("空文件保留选择入口，不上传", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn(async (url: string) =>
      ok(url.endsWith("/board") ? { columns: [] } : { items: [] }),
    );
    vi.stubGlobal("fetch", fetchMock);
    render(<ReviewsPage />);
    await user.upload(
      screen.getByLabelText("选择录音"),
      new File([], "empty.mp3", { type: "audio/mpeg" }),
    );
    expect(await screen.findByRole("alert")).toHaveTextContent("录音为空");
    expect(screen.queryByText("开始复盘")).toBeNull();
    expect(fetchMock.mock.calls.some(([url]) => url.includes("upload-audio"))).toBe(false);
  });
});
function installRecorder() {
  const release = vi.fn();
  const stream = { getTracks: () => [{ stop: release }] };
  class Recorder {
    state = "inactive";
    mimeType = "audio/mp4";
    stream = stream;
    ondataavailable?: (event: { data: Blob }) => void;
    onstop?: () => void;
    start() {
      this.state = "recording";
    }
    stop() {
      this.state = "inactive";
      this.ondataavailable?.({ data: new Blob(["audio"], { type: this.mimeType }) });
      this.onstop?.();
    }
  }
  vi.stubGlobal("MediaRecorder", Recorder);
  vi.stubGlobal(
    "navigator",
    Object.create(navigator, { mediaDevices: { value: { getUserMedia: async () => stream } } }),
  );
  return release;
}

describe("麦克风使用", () => {
  it("离开录音复盘时停止采集，尚未确认的录音不会上传", async () => {
    const user = userEvent.setup();
    const release = installRecorder();
    const fetchMock = vi.fn(async (url: string) =>
      ok(url.endsWith("/board") ? { columns: [] } : { items: [] }),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { unmount } = render(<ReviewsPage />);
    await user.click(screen.getByRole("button", { name: "使用麦克风录制" }));
    expect(await screen.findByText("正在录制")).toBeVisible();
    unmount();
    expect(release).toHaveBeenCalled();
    expect(fetchMock.mock.calls.some(([path]) => path.includes("upload-audio"))).toBe(false);
  });
  it("语音回答沿用个人识别服务，结果追加到草稿并等待核对", async () => {
    const user = userEvent.setup();
    const release = installRecorder();
    const forms: FormData[] = [];
    const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/settings/speech"))
        return ok({ asr_provider: "local_sensevoice", auto_vad: false, tts_provider: "browser" });
      if (url.endsWith("/speech/transcribe")) {
        forms.push(init?.body as FormData);
        return ok({ text: "从日志中确认原因" });
      }
      return ok({
        session: { status: "active", interview_type: "tech_1", blueprint: { mode: "voice" } },
        current_turn_id: "first",
        turns: [
          {
            id: "first",
            turn_index: 1,
            status: "active",
            topic_key: "beh.conflict",
            question_text: "你如何解决问题？",
            followups: [],
          },
        ],
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<Session />);
    await screen.findByText("语音服务转写");
    expect(screen.getByRole("checkbox", { name: "停顿后结束录音" })).not.toBeChecked();
    const answer = screen.getByRole("textbox", { name: "你的回答" });
    await user.type(answer, "回看故障现场");
    await user.click(screen.getByRole("button", { name: "开始录音" }));
    expect(answer).toBeDisabled();
    await user.click(await screen.findByRole("button", { name: /结束录音/ }));
    await waitFor(() => expect(answer).toHaveValue("回看故障现场\n从日志中确认原因"));
    expect(answer).toBeEnabled();
    expect(release).toHaveBeenCalled();
    expect(forms[0].get("provider")).toBe("local_sensevoice");
    expect((forms[0].get("file") as File).name).toBe("answer.m4a");
    expect(fetchMock.mock.calls.some(([path]) => path.endsWith("/answer"))).toBe(false);
  });
});
