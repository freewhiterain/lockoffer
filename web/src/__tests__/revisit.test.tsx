// @vitest-environment jsdom
import type { ReactNode } from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import Revisit from "@/components/interviews/Revisit";

vi.mock("next/navigation", () => ({ useRouter: () => ({ push: vi.fn() }) }));
vi.mock("next/link", () => ({
  default: ({ href, children }: { href: string; children: ReactNode }) => (
    <a href={href}>{children}</a>
  ),
}));

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const original = {
  id: "second",
  question_text: "何时添加索引？",
  answer_text: "先看数据量。",
  score: 45,
  retry_question_text: "为何没有使用索引？",
  retry_answer_text: null,
  retry_score: null,
  retry_diff_summary: null,
};
const saved = {
  ...original,
  retry_answer_text: "检查是否有隐式转换。",
  retry_score: 80,
  retry_diff_summary: "给出了排查思路。",
  evaluation: { retry_evaluation: { improvements: ["再用执行计划确认。"] } },
};
const unrelated = { ...saved, id: "first", retry_answer_text: "其他题的重答" };
const ok = (data: unknown) => Response.json({ data });
const snapshot = (turn: unknown, id = "session") =>
  ok({ session: { id }, turns: [unrelated, turn] });
const conflict = () =>
  Response.json({ code: 40901, message: "这道题已经完成二刷" }, { status: 409 });
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

function setup() {
  const requests: string[] = [];
  const api = {
    requests,
    start: () => ok({ retry_question_text: original.retry_question_text }),
    submit: async (): Promise<Response> => { throw new TypeError("连接中断"); },
    read: () => snapshot(saved),
    status: "pending",
  };
  vi.stubGlobal("fetch", async (url: string, init: RequestInit = {}) => {
    const path = url.replace("/api/v1/interviews/", "");
    requests.push((init.method ?? "GET") + " " + path.split("?")[0]);
    if (path === "turns/second/retry/start") return api.start();
    if (path === "turns/second/retry/submit") return api.submit();
    if (path === "sessions/session") return api.read();
    if (!path.startsWith("mistakes?")) throw new Error(path);
    const selected = new URLSearchParams(path.split("?")[1]).get("status");
    const item = {
      turn_id: original.id,
      session_id: "session",
      question_text: original.question_text,
      initial_score: original.score,
      topic_label: "索引",
      improvements: [],
      status: api.status,
      action: api.status === "needs_practice" ? { body: { total_questions: 1 } } : null,
    };
    const items = selected === api.status ? [item] : [];
    return ok({
      items,
      total: items.length,
      counts: { pending: 0, passed: 0, needs_practice: 0, [api.status]: 1 },
      page: 1,
      page_size: 10,
    });
  });
  render(<Revisit mistakes />);
  return api;
}

async function submit(answer = saved.retry_answer_text) {
  fireEvent.click(await screen.findByRole("button", { name: "二刷这道题" }));
  click("生成二刷题");
  const field = await screen.findByRole("textbox", { name: "你的回答" });
  fireEvent.change(field, { target: { value: answer } });
  click("提交并对比");
  return field;
}

const recovery = [
  "GET mistakes",
  "POST turns/second/retry/start",
  "POST turns/second/retry/submit",
  "GET sessions/session",
];

it("提交回执丢失时按题号恢复已保存的对比，包括零分、原文和二刷建议", async () => {
  const api = setup();
  api.read = () => snapshot({ ...saved, retry_score: 0 });
  await submit();
  expect(await screen.findByText("重答 0 分")).toBeVisible();
  for (const text of [
    original.answer_text,
    saved.retry_question_text,
    saved.retry_answer_text,
    saved.retry_diff_summary,
    "再用执行计划确认。",
  ]) expect(screen.getByText(text)).toBeVisible();
  expect(screen.queryByText(unrelated.retry_answer_text)).not.toBeInTheDocument();
  expect(screen.queryByRole("textbox")).not.toBeInTheDocument();
  expect(api.requests).toEqual(recovery);
});

it("提交中锁定编辑，断线后未查到结果时保留草稿，只在用户再次确认时写入", async () => {
  const api = setup();
  let interrupt!: () => void;
  api.submit = () => new Promise((_, reject) => {
    interrupt = () => reject(new TypeError("连接中断"));
  });
  api.read = () => snapshot(original);
  const draft = "  先分析索引条件。  ";
  const field = await submit(draft);
  expect(field).toBeDisabled();
  expect(screen.getByRole("button", { name: "正在比较…" })).toBeDisabled();
  interrupt();
  expect(await screen.findByRole("alert")).toHaveTextContent("草稿");
  expect(field).toHaveValue(draft);
  expect(field).toBeEnabled();
  expect(api.requests).toEqual(recovery);
  api.submit = async () => ok({
    comparison: {
      turn_id: original.id,
      initial_answer: original.answer_text,
      retry_answer: draft.trim(),
      retry_score: 65,
      diff_summary: "已记录重答。",
    },
  });
  click("提交并对比");
  expect(await screen.findByText("已记录重答。")).toBeVisible();
  expect(api.requests).toEqual([...recovery, "POST turns/second/retry/submit"]);
});

it("出题和提交两次回执都丢失时，重查失败也能看到二刷题和草稿", async () => {
  const api = setup();
  api.start = () => { throw new TypeError("连接中断"); };
  let reads = 0;
  api.read = () => ++reads === 1
    ? snapshot(original)
    : Response.json({ message: "查询超时" }, { status: 504 });
  const draft = "  有隐式类型转换吗？  ";
  await submit(draft);
  expect(await screen.findByRole("alert")).toHaveTextContent("查询超时");
  expect(screen.getByText(original.retry_question_text)).toBeVisible();
  expect(screen.getByRole("textbox")).toHaveValue(draft);
  expect(screen.getByRole("button", { name: "提交并对比" })).toBeDisabled();
  api.read = () => snapshot({ ...saved, retry_answer_text: draft.trim() });
  click("重试");
  expect(await screen.findByText(saved.retry_diff_summary)).toBeVisible();
  expect(screen.queryByText("查看本次草稿")).not.toBeInTheDocument();
  expect(api.requests).toEqual([
    "GET mistakes",
    "POST turns/second/retry/start",
    "GET sessions/session",
    "POST turns/second/retry/submit",
    "GET sessions/session",
    "GET sessions/session",
  ]);
});

it("另一窗口已经二刷，读取失败后只重试查询，并把本次草稿与已保存的回答分开", async () => {
  const api = setup();
  api.submit = async () => conflict();
  api.read = () => Response.json({ message: "暂时无法读取" }, { status: 503 });
  const draft = "这是当前窗口尚未保存的内容";
  const field = await submit(draft);
  expect(await screen.findByRole("alert")).toHaveTextContent("暂时无法读取");
  expect(field).toHaveValue(draft);
  expect(screen.getByRole("button", { name: "提交并对比" })).toBeDisabled();
  api.read = () => snapshot(saved);
  click("重试");
  expect(await screen.findByText(saved.retry_answer_text)).toBeVisible();
  expect(screen.getByRole("alert")).toHaveTextContent("不同");
  fireEvent.click(screen.getByText("查看本次草稿"));
  expect(screen.getByText(draft)).toBeVisible();
  expect(screen.queryByRole("button", { name: "提交并对比" })).not.toBeInTheDocument();
  expect(api.requests).toEqual([...recovery, "GET sessions/session"]);
});

it.each([
  ["needs_practice", "继续练习", 63],
  ["passed", "已通过", 80],
] as const)("关闭对比并刷新页面后从%s重新打开，只读本场记录", async (status, tab, score) => {
  const api = setup();
  api.status = status;
  api.read = () => snapshot({ ...saved, retry_score: score });
  await submit();
  fireEvent.click(await screen.findByRole("button", { name: "回到错题本" }));
  cleanup();
  render(<Revisit mistakes />);
  click(new RegExp("^" + tab));
  const history = await screen.findByRole("button", { name: "查看二刷对比" });
  if (status === "needs_practice") expect(screen.getByText("专项练习")).toBeVisible();
  fireEvent.click(history);
  const dialog = within(screen.getByRole("dialog"));
  expect(await dialog.findByText("重答 " + score + " 分")).toBeVisible();
  expect(dialog.getByText(original.answer_text)).toBeVisible();
  expect(dialog.getByText(saved.retry_answer_text)).toBeVisible();
  expect(dialog.queryByRole("textbox")).not.toBeInTheDocument();
  expect(api.requests.filter((request) => request.startsWith("POST"))).toEqual(recovery.slice(1, 3));
  expect(api.requests.at(-1)).toBe("GET sessions/session");
});

it("列表过期时出题返回 409，直接读取已完成的对比", async () => {
  const api = setup();
  api.start = conflict;
  fireEvent.click(await screen.findByRole("button", { name: "二刷这道题" }));
  click("生成二刷题");
  expect(await screen.findByText(saved.retry_answer_text)).toBeVisible();
  expect(api.requests).toEqual(["GET mistakes", "POST turns/second/retry/start", "GET sessions/session"]);
});

it("明确未保存的评分失败直接显示原提示和草稿", async () => {
  const api = setup();
  const message = "二刷评分暂时不可用，回答未保存，请稍后重试。";
  api.submit = async () => Response.json({ code: 50301, message }, { status: 503 });
  const field = await submit();
  expect(await screen.findByRole("alert")).toHaveTextContent(message);
  expect(field).toHaveValue(saved.retry_answer_text);
  expect(field).toBeEnabled();
  expect(api.requests).toEqual(recovery.slice(0, 3));
});

it.each([
  ["场次不匹配", () => snapshot(saved, "other")],
  ["题目不匹配", () => snapshot(unrelated)],
  ["二刷字段缺失", () => snapshot({ id: original.id })],
  ["只包含分数", () => snapshot({ ...original, retry_score: 0 })],
] as const)("回执不完整且快照%s时不展示其他记录", async (_, read) => {
  const api = setup();
  api.submit = async () => ok({});
  api.read = read;
  const field = await submit();
  expect(await screen.findByRole("alert")).toHaveTextContent("二刷");
  expect(screen.queryByText(unrelated.retry_answer_text)).not.toBeInTheDocument();
  expect(field).toHaveValue(saved.retry_answer_text);
  expect(screen.getByRole("button", { name: "提交并对比" })).toBeDisabled();
  expect(api.requests).toEqual(recovery);
});
