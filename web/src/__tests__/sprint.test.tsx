// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import SprintPage from "@/app/(workspace)/sprint/[applicationId]/page";
import { formatShortDate } from "@/lib/format";

vi.mock("next/navigation", () => ({
  useParams: () => ({ applicationId: "application" }),
}));

const interview = "2027-02-01T12:30:00Z";
const plan = {
  company: "远山",
  job_title: "研发工程师",
  generated_at: "2027-01-30T08:30:00Z",
  interview_at: interview,
  resume_version: 2,
  preparation_plan: [
    { title: "复习易错题", minutes: 15, tasks: ["复习事务隔离"] },
    { title: "检查设备", minutes: 5, tasks: ["确认入场链接"] },
  ],
  top_questions: [
    {
      topic_label: "索引",
      topic_key: "mysql.index",
      basis: "岗位必备",
      question_text: "如何选择索引？",
      resume_evidence: "通过联合索引降低了查询延迟。",
      answer_skeleton: ["说明慢查询的原因"],
    },
    {
      topic_label: "持久化",
      topic_key: "redis.persistence",
      basis: "近期失分",
      question_text: "如何配置持久化？",
      answer_skeleton: ["对比写入开销"],
    },
  ],
  rescue_cards: [],
  resume_metrics: ["10,000 QPS"],
  reverse_questions: ["团队如何分工？"],
};

function result(changes: Record<string, unknown> = {}) {
  return new Response(JSON.stringify({ data: { content: { ...plan, ...changes } } }));
}

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it("在面试当地时间与投递版本下逐项准备，并结合简历原文练习", async () => {
  const user = userEvent.setup();
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => result()),
  );
  render(<SprintPage />);
  expect(await screen.findByText(formatShortDate(interview))).toHaveAttribute(
    "datetime",
    interview,
  );
  expect(screen.getByText("投递简历 v2")).toBeInTheDocument();
  expect(screen.getByText("15 分钟")).toBeInTheDocument();
  await user.click(screen.getByRole("checkbox", { name: "复习事务隔离" }));
  expect(screen.getByText("已完成 1 / 2")).toBeInTheDocument();
  expect(screen.getByText("岗位必备")).toBeInTheDocument();
  const first = screen.getByText("如何选择索引？").closest("summary")!;
  first.focus();
  await user.keyboard("{Enter}");
  expect(first.closest("details")).toHaveAttribute("open");
  expect(screen.getByText("通过联合索引降低了查询延迟。")).toBeVisible();
  expect(screen.getByText("10,000 QPS")).toBeVisible();
  await user.click(screen.getByRole("button", { name: "展开全部提纲" }));
  expect(screen.getByText("对比写入开销").closest("details")).toHaveAttribute("open");
  await user.click(screen.getByRole("button", { name: "收起提纲" }));
  expect(first.closest("details")).not.toHaveAttribute("open");
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("切回窗口同步改期，保留展开状态，入场前不显示零分钟", async () => {
  const next = "2027-02-02T09:30:00Z";
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(result())
      .mockResolvedValueOnce(
        result({
          interview_at: next,
          preparation_plan: [{ title: "准备入场", minutes: 0, tasks: ["确认网络"] }],
        }),
      ),
  );
  render(<SprintPage />);
  fireEvent.click(await screen.findByText("如何选择索引？"));
  fireEvent.focus(window);
  expect(await screen.findByText(formatShortDate(next))).toBeVisible();
  expect(screen.queryByText(formatShortDate(interview))).toBeNull();
  expect(screen.getByText("现在")).toBeVisible();
  expect(screen.queryByText("0 分钟")).toBeNull();
  expect(screen.getByText("如何选择索引？").closest("details")).toHaveAttribute("open");
  expect(fetch).toHaveBeenCalledTimes(2);
});

it("尚未排期的冲刺包可直接安排日程，不显示过期的倒计时", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      result({
        interview_at: null,
        resume_version: null,
        hours_until_interview: 0,
      }),
    ),
  );
  render(<SprintPage />);
  expect(await screen.findByRole("link", { name: "安排面试" })).toHaveAttribute(
    "href",
    "/schedule?application_id=application",
  );
  expect(screen.queryByText(/0 小时|简历 v/)).toBeNull();
});

it("重新生成期间不重复查询，较早的读取即使最后返回也不能覆盖新题", async () => {
  let stale!: (value: Response) => void;
  let generated!: (value: Response) => void;
  vi.stubGlobal(
    "fetch",
    vi
      .fn()
      .mockResolvedValueOnce(result())
      .mockImplementationOnce(
        () =>
          new Promise<Response>((resolve) => {
            stale = resolve;
          }),
      )
      .mockImplementationOnce(
        () =>
          new Promise<Response>((resolve) => {
            generated = resolve;
          }),
      ),
  );
  render(<SprintPage />);
  const generate = await screen.findByRole("button", { name: "重新生成" });
  fireEvent.focus(window);
  await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
  fireEvent.click(generate);
  fireEvent.focus(window);
  expect(fetch).toHaveBeenCalledTimes(3);
  generated(result({ resume_version: 3 }));
  await screen.findByText("投递简历 v3");
  await act(async () => stale(result()));
  expect(screen.getByText("投递简历 v3")).toBeVisible();
  expect(screen.queryByText("投递简历 v2")).toBeNull();
});

it("刷新失效包后不显示旧资料，也不自动付费重新生成", async () => {
  const missing = new Response(JSON.stringify({ message: "该投递还没有生成突击包" }), {
    status: 404,
  });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValueOnce(result()).mockResolvedValueOnce(missing));
  render(<SprintPage />);
  await screen.findByText("如何选择索引？");
  fireEvent.focus(window);
  expect(await screen.findByRole("button", { name: "生成冲刺包" })).toBeVisible();
  expect(screen.queryByText("如何选择索引？")).toBeNull();
  expect(fetch).toHaveBeenCalledTimes(2);
});
