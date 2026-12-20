// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import ReviewsPage from "@/app/(workspace)/reviews/page";
import UploadPage from "@/app/(workspace)/reviews/upload/page";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

const original = { session_id: "review", job_id: "asr" };
const scoring = { session_id: "review", job_id: "score" };
const transcript = {
  ...original,
  reason: "speaker_labels",
  segments: ["你好。", "数据量有多大？", "每天", "十万条。", "峰值呢？", "每秒多少？", "三百。"].map(
    (text, index) => ({
      id: index + 1,
      speaker: "A",
      text,
      start_seconds: index * 1.5,
      end_seconds: index * 1.5 + 1.25,
    }),
  ),
};

function ok(data: unknown) {
  return new Response(JSON.stringify({ code: 0, data }));
}

function fail(message: string, status = 409) {
  return new Response(JSON.stringify({ message }), { status });
}

function mockReview({
  history = () => ok({
    items: [
      { session_kind: "real_audio_review", id: "review", status: "failed" },
      { session_kind: "mock_interview", id: "mock", status: "failed" },
    ],
  }),
  recording,
  upload = original,
  get = () => ok(transcript),
  confirm = () => ok(scoring),
  poll = () => ok({ status: "completed", progress: 100, result: scoring }),
}: {
  history?: () => Response;
  recording?: (init?: RequestInit) => Response | Promise<Response>;
  upload?: typeof original;
  get?: () => Response;
  confirm?: () => Response | Promise<Response>;
  poll?: () => Response;
} = {}) {
  const requests = vi.fn(async (url: string, init?: RequestInit) => {
    if (url.endsWith("/applications/board")) return ok({ columns: [] });
    if (url.endsWith("/interviews/sessions")) return history();
    if (url.endsWith("/reviews/upload-audio")) return ok(upload);
    if (url.endsWith("/jobs/other")) return ok({ status: "running", progress: 30 });
    if (url.endsWith("/jobs/asr"))
      return ok({
        status: "failed",
        progress: 45,
        result: { session_id: "review", needs_confirmation: true, reason: "speaker_labels" },
      });
    if (url.endsWith("/reviews/review/recording") && recording) return recording(init);
    if (url.endsWith("/reviews/review/transcript")) return get();
    if (url.endsWith("/reviews/review/confirm-transcript")) return confirm();
    if (url.endsWith("/jobs/score")) return poll();
    throw new Error("Unexpected " + init?.method + " " + url);
  });
  vi.stubGlobal("fetch", requests);
  return requests;
}

function choice(id: number, name: string, part?: number) {
  const suffix = part ? "第 " + part + " 部分" : "";
  const group = screen.getByRole("group", { name: "第 " + id + " 段" + suffix });
  return within(group).getByRole("radio", { name });
}

async function openHistory(user: ReturnType<typeof userEvent.setup>) {
  const view = render(<ReviewsPage />);
  await user.click(await screen.findByRole("button", { name: "核对转写" }));
  await screen.findByRole("heading", { name: "核对转写" });
  return view;
}

describe("录音复盘转写核对", () => {
  it("上传后核对无说话人区分的片段，只提交编号和角色，使用新任务查看报告", async () => {
    const user = userEvent.setup();
    let polls = 0;
    const requests = mockReview({
      poll: () => ++polls === 1
        ? ok({ status: "running", progress: 70 })
        : ok({ status: "completed", progress: 100, result: scoring }),
    });
    render(<UploadPage />);
    await user.upload(screen.getByLabelText("选择录音"), new File(["abc"], "面试.wav"));
    expect(await screen.findByRole("button", { name: "核对转写" })).toBeDisabled();
    await user.click(screen.getByText("开始复盘"));
    await screen.findByText("转写待核对");
    await user.click(screen.getByRole("button", { name: "核对转写" }));
    expect(await screen.findByText(/未能区分说话人/)).toBeVisible();
    expect(screen.getByText("00:01 – 00:02")).toBeVisible();
    expect(screen.queryByText(/按说话人批量/)).toBeNull();
    expect(screen.queryByRole("radio", { checked: true })).toBeNull();
    expect(screen.getByText("确认并继续复盘")).toBeDisabled();
    await user.click(screen.getByText("定位第 1 段"));
    expect(choice(1, "提问")).toHaveFocus();
    await user.keyboard("{ArrowLeft}");
    expect(choice(1, "忽略")).toBeChecked();
    const roles = ["提问", "回答", "回答", "追问", "追问", "回答"];
    for (const [index, name] of roles.entries()) await user.click(choice(index + 2, name));
    await user.click(screen.getByText("确认并继续复盘"));
    expect(await screen.findByText(/已确认转写/)).toBeVisible();
    const posts = requests.mock.calls.filter(([url]) => url.endsWith("/confirm-transcript"));
    expect(posts).toHaveLength(1);
    expect(posts[0][1]?.method).toBe("POST");
    expect(JSON.parse(String(posts[0][1]?.body))).toEqual({
      job_id: "asr",
      assignments: [
        { id: 1, role: "ignore" },
        { id: 2, role: "interviewer" },
        { id: 3, role: "candidate" },
        { id: 4, role: "candidate" },
        { id: 5, role: "followup" },
        { id: 6, role: "followup" },
        { id: 7, role: "candidate" },
      ],
    });
    await user.click(screen.getByLabelText("刷新处理进度"));
    expect(await screen.findByRole("link", { name: "查看复盘报告" })).toHaveAttribute(
      "href",
      "/interviews/review/report",
    );
    expect(polls).toBe(2);
    await user.click(screen.getByText("添加另一段录音"));
    expect(screen.getByLabelText("选择录音")).toBeInTheDocument();
  });

  it("刷新后从失败记录重新读取原文，批量标记保留已选角色且仍可逐段调整", async () => {
    const user = userEvent.setup();
    const get = vi.fn(() => ok({
      ...transcript,
      reason: "segmentation",
      segments: transcript.segments.map((segment) => ({
        ...segment,
        speaker: [3, 4, 7].includes(segment.id) ? "B" : "A",
      })),
    }));
    mockReview({ get });
    const first = await openHistory(user);
    await screen.findByText(/未能确定问答边界/);
    first.unmount();
    await openHistory(user);
    await screen.findByText(/未能确定问答边界/);
    expect(get).toHaveBeenCalledTimes(2);
    expect(screen.queryByRole("radio", { checked: true })).toBeNull();
    await user.click(choice(1, "忽略"));
    await user.click(screen.getByText(/按说话人批量/));
    await user.click(screen.getByRole("button", { name: "A 未选片段标为提问" }));
    await user.click(screen.getByRole("button", { name: "B 未选片段标为回答" }));
    expect(choice(1, "忽略")).toBeChecked();
    expect(choice(2, "提问")).toBeChecked();
    expect(choice(7, "回答")).toBeChecked();
    await user.click(choice(5, "追问"));
    expect(screen.getByText("确认并继续复盘")).toBeDisabled();
    await user.click(choice(6, "追问"));
    expect(choice(5, "追问")).toBeChecked();
    expect(screen.getByText("确认并继续复盘")).toBeEnabled();
  });

  it("缺少有效问答或追问顺序错误时不可提交，忽略无关片段后合并连续原话", async () => {
    const user = userEvent.setup();
    mockReview({ get: () => ok({ ...transcript, segments: transcript.segments.slice(0, 4) }) });
    await openHistory(user);
    await screen.findByText("你好。");
    for (const id of [1, 2, 3, 4]) await user.click(choice(id, "忽略"));
    expect(screen.getByRole("alert")).toHaveTextContent("至少需要一组完整的问答");
    await user.click(choice(1, "回答"));
    expect(screen.getByRole("alert")).toHaveTextContent("先标出面试官的提问");
    await user.click(choice(1, "提问"));
    await user.click(choice(3, "追问"));
    expect(screen.getByRole("alert")).toHaveTextContent("追问只能接在回答之后");
    await user.click(choice(2, "回答"));
    expect(screen.getByRole("alert")).toHaveTextContent("缺少回答");
    expect(screen.getByText("确认并继续复盘")).toBeDisabled();
    await user.click(choice(2, "忽略"));
    await user.click(choice(3, "提问"));
    await user.click(choice(4, "回答"));
    expect(screen.getByText("确认并继续复盘")).toBeEnabled();
  });

  it("旧记录无法恢复时展示服务端提示，支持重试、空转写和返回上传", async () => {
    const user = userEvent.setup();
    const get = vi.fn(() => ok({ ...transcript, segments: [] }))
      .mockReturnValueOnce(fail("这份录音没有可核对的转写，请重新上传。"));
    mockReview({ get });
    await openHistory(user);
    expect(await screen.findByRole("alert")).toHaveTextContent("这份录音没有可核对的转写");
    await user.click(screen.getByText("重试"));
    expect(await screen.findByRole("alert")).toHaveTextContent("返回录音记录重新上传");
    await user.click(screen.getByText("返回录音记录"));
    expect(screen.getByLabelText("选择录音")).toBeInTheDocument();
  });

  it("拒绝重复提交，网络失败后保留用户选择并允许再次确认", async () => {
    const user = userEvent.setup();
    let finish!: (value: Response) => void;
    const pending = new Promise<Response>((resolve) => { finish = resolve; });
    const confirm = vi.fn(async () => ok(scoring)).mockReturnValueOnce(pending);
    mockReview({
      get: () => ok({ ...transcript, segments: transcript.segments.slice(0, 2) }),
      confirm,
    });
    await openHistory(user);
    await screen.findByText("你好。");
    await user.click(choice(1, "提问"));
    await user.click(choice(2, "回答"));
    await user.dblClick(screen.getByText("确认并继续复盘"));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(screen.getByText("正在提交…")).toBeDisabled();
    expect(screen.getByText("返回录音记录")).toBeDisabled();
    expect(choice(2, "忽略")).toBeDisabled();
    finish(fail("连接中断", 503));
    expect(await screen.findByRole("alert")).toHaveTextContent("连接中断");
    expect(choice(2, "回答")).toBeChecked();
    await user.click(screen.getByText("确认并继续复盘"));
    expect(await screen.findByText("复盘报告已生成")).toBeVisible();
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it("只给可恢复的失败录音提供核对入口，另一个标签页确认后不再重复提交", async () => {
    const user = userEvent.setup();
    const record = { session_kind: "real_audio_review", id: "review" };
    const history = vi.fn(() => ok({ items: [{ ...record, status: "completed" }] }))
      .mockImplementationOnce(() => ok({
        items: [
          { ...record, status: "failed", needs_confirmation: true },
          { ...record, status: "failed", id: "broken", needs_confirmation: false },
        ],
      }));
    const confirm = vi.fn(() => fail("转写已确认，请查看最新记录。", 409));
    mockReview({
      history,
      confirm,
      get: () => ok({ ...transcript, segments: transcript.segments.slice(0, 2) }),
    });
    render(<ReviewsPage />);
    await screen.findByText("待核对");
    expect(screen.getByText("处理失败")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "核对转写" }));
    await screen.findByText("你好。");
    await user.click(choice(1, "提问"));
    await user.click(choice(2, "回答"));
    await user.click(screen.getByText("确认并继续复盘"));
    expect(await screen.findByRole("alert")).toHaveTextContent("转写已确认");
    expect(screen.queryByText("确认并继续复盘")).toBeNull();
    expect(choice(2, "忽略")).toBeDisabled();
    await user.click(screen.getByRole("button", { name: "查看最新记录" }));
    expect(await screen.findByRole("link", { name: "查看报告" })).toHaveAttribute(
      "href", "/interviews/review/report",
    );
    expect(confirm).toHaveBeenCalledOnce();
  });

  it("查看旧转写再返回时继续跟踪正在处理的另一份录音", async () => {
    const user = userEvent.setup();
    const requests = mockReview({ upload: { session_id: "other", job_id: "other" } });
    render(<ReviewsPage />);
    await user.upload(screen.getByLabelText("选择录音"), new File(["abc"], "另一份.wav"));
    await user.click(screen.getByText("开始复盘"));
    await screen.findByText("转写录音");
    await user.click(await screen.findByRole("button", { name: "核对转写" }));
    await screen.findByText("你好。");
    await user.click(screen.getByText("返回录音记录"));
    expect(await screen.findByText("转写录音")).toBeVisible();
    expect(requests.mock.calls.filter(([url]) => url.endsWith("/jobs/other")).length).toBeGreaterThanOrEqual(2);
    expect(requests.mock.calls.filter(([url]) => url.endsWith("/reviews/upload-audio"))).toHaveLength(1);
  });

  it("同一段可多次拆分，按原文顺序提交绝对 Unicode 码点，保留原段时间", async () => {
    const user = userEvent.setup();
    const text = "谁🛫？我。还有？有！";
    const requests = mockReview({
      get: () => ok({ ...transcript, segments: [{ ...transcript.segments[0], text }] }),
    });
    await openHistory(user);
    await screen.findByText(text);
    const open = () => user.click(screen.getByRole("button", { name: "拆分第 1 段" }));
    await open();
    const area = screen.getByRole<HTMLTextAreaElement>("textbox", { name: "第 1 段原文" });
    expect(area).toHaveAttribute("readonly");
    expect(area).toHaveValue(text);
    expect(screen.getByText("在此拆分")).toBeDisabled();
    area.setSelectionRange("谁🛫？我。".length, "谁🛫？我。".length);
    fireEvent.select(area);
    expect(screen.getByText("在第 5 个字后拆分")).toBeVisible();
    await user.click(screen.getByText("在此拆分"));
    expect(screen.getByText("谁🛫？我。")).toBeVisible();
    await open();
    const position = screen.getByRole("slider");
    fireEvent.change(position, { target: { value: 5 } });
    expect(screen.getByText("这里已拆分")).toBeVisible();
    expect(screen.getByText("在此拆分")).toBeDisabled();
    fireEvent.change(position, { target: { value: 4 } });
    await user.click(screen.getByLabelText("向前一个字"));
    await user.click(screen.getByText("在此拆分"));
    await user.click(choice(1, "提问", 1));
    await user.click(screen.getByText("定位第 1 段第 2 部分"));
    expect(choice(1, "提问", 2)).toHaveFocus();
    await user.click(choice(1, "回答", 2));
    await open();
    fireEvent.change(screen.getByRole("slider"), { target: { value: 8 } });
    await user.click(screen.getByText("在此拆分"));
    await user.click(choice(1, "追问", 3));
    await user.click(choice(1, "回答", 4));
    expect(screen.getAllByText("00:00 – 00:01")).toHaveLength(1);
    expect(screen.getByText("已标记 4 / 4 段")).toBeVisible();
    await user.click(screen.getByText("确认并继续复盘"));
    await screen.findByText("复盘报告已生成");
    const confirm = requests.mock.calls.find(([url]) => url.endsWith("/confirm-transcript"));
    expect(JSON.parse(String(confirm?.[1]?.body))).toEqual({
      job_id: "asr",
      assignments: [
        { id: 1, role: "interviewer", end: 3 },
        { id: 1, role: "candidate", end: 5 },
        { id: 1, role: "followup", end: 8 },
        { id: 1, role: "candidate" },
      ],
    });
  });

  it("拒绝空白切片，撤销拆分后恢复原文与原角色，取消时不会误提交", async () => {
    const user = userEvent.setup();
    const text = "好。  补充。";
    mockReview({ get: () => ok({
      ...transcript,
      segments: [transcript.segments[0], { ...transcript.segments[1], text }],
    }) });
    await openHistory(user);
    await screen.findByText(text.replace("  ", " "));
    await user.click(choice(1, "提问"));
    await user.click(choice(2, "回答"));
    const open = () => user.click(screen.getByRole("button", { name: "拆分第 2 段" }));
    await open();
    expect(screen.getByText("确认并继续复盘")).toBeDisabled();
    fireEvent.change(screen.getByRole("slider"), { target: { value: 2 } });
    await user.click(screen.getByText("在此拆分"));
    expect(screen.getByText("确认并继续复盘")).toBeDisabled();
    await open();
    fireEvent.change(screen.getByRole("slider"), { target: { value: 4 } });
    expect(screen.getByText("在此拆分")).toBeDisabled();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("textbox")).toBeNull();
    await user.click(choice(2, "忽略", 2));
    await user.click(screen.getByLabelText("撤销第 2 段第 1 处拆分"));
    expect(choice(2, "回答")).toBeChecked();
    expect(screen.getByText(text.replace("  ", " ")).textContent).toBe(text);
    expect(screen.getByText("确认并继续复盘")).toBeEnabled();
  });

  it("历史记录持续刷新，直到遇到需要核对的录音即停止", async () => {
    vi.useFakeTimers();
    const record = { session_kind: "real_audio_review", id: "review" };
    let refreshes = 0;
    mockReview({ history: () => ok({
      items: [{ ...record, status: ++refreshes < 3 ? "evaluating" : "failed", needs_confirmation: refreshes >= 3 }],
    }) });
    await act(async () => { render(<ReviewsPage />); });
    expect(screen.getByText("整理中")).toBeVisible();
    await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
    expect(screen.getByText("整理中")).toBeVisible();
    await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
    expect(screen.getByRole("button", { name: "核对转写" })).toBeEnabled();
    await act(async () => { await vi.advanceTimersByTimeAsync(8000); });
    expect(refreshes).toBe(3);
  });
});


describe("录音核对回听", () => {
  function setupAudio() {
    const create = vi.fn(() => "blob:test");
    const revoke = vi.fn();
    vi.stubGlobal("URL", class extends URL {
      static createObjectURL = create;
      static revokeObjectURL = revoke;
    });
    const play = vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue();
    const pause = vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
    vi.spyOn(HTMLMediaElement.prototype, "load").mockImplementation(() => {});
    return { create, revoke, play, pause };
  }
  it("只按需读取一次，能暂停、继续、跳到指定片段并在结束时停止", async () => {
    const user = userEvent.setup();
    const { create, revoke, play, pause } = setupAudio();
    const recording = vi.fn(() => new Response("audio"));
    mockReview({ recording });
    const view = await openHistory(user);
    const audio = view.container.querySelector("audio")!;
    const click = async (name: string) => user.click(await screen.findByRole("button", { name }));
    expect(recording).not.toHaveBeenCalled();
    await click("回听第 1 段");
    audio.currentTime = 0.6;
    await click("暂停第 1 段");
    expect(pause).toHaveBeenCalled();
    await click("继续第 1 段");
    expect(audio.currentTime).toBe(0.6);
    await click("回听第 2 段");
    expect(audio.currentTime).toBe(1.5);
    expect(recording).toHaveBeenCalledTimes(1);
    expect(play).toHaveBeenCalledTimes(3);
    expect(create).toHaveBeenCalledTimes(1);
    audio.currentTime = 2.76;
    fireEvent.timeUpdate(audio);
    expect(screen.getByRole("button", { name: "回听第 2 段" })).toBeEnabled();
    view.unmount();
    expect(revoke).toHaveBeenCalledWith("blob:test");
  });

  it("加载时切换只播放最后选择的片段，离开页面取消请求", async () => {
    const user = userEvent.setup();
    const { play } = setupAudio();
    let finish!: (response: Response) => void;
    let signal: AbortSignal | null | undefined;
    const recording = vi.fn((init?: RequestInit) => {
      signal = init?.signal;
      return new Promise<Response>((resolve) => { finish = resolve; });
    });
    mockReview({ recording });
    const view = await openHistory(user);
    await user.click(await screen.findByRole("button", { name: "回听第 1 段" }));
    await user.click(screen.getByRole("button", { name: "回听第 2 段" }));
    expect(recording).toHaveBeenCalledTimes(1);
    await act(async () => finish(new Response("audio")));
    expect(play).toHaveBeenCalledTimes(1);
    expect(view.container.querySelector("audio")!.currentTime).toBe(1.5);
    view.unmount();
    expect(signal?.aborted).toBe(true);
  });

  it("没有时长时可试听整段，下载失败仍可标记并重试", async () => {
    const user = userEvent.setup();
    setupAudio();
    const recording = vi.fn().mockResolvedValueOnce(fail("不可用", 503))
      .mockResolvedValueOnce(new Response("audio"));
    mockReview({ recording, get: () => ok({ ...transcript, segments: [
      { ...transcript.segments[0], start_seconds: 0, end_seconds: 0 },
      transcript.segments[1],
    ] }) });
    await openHistory(user);
    const button = await screen.findByRole("button", { name: "试听完整录音" });
    await user.click(button);
    expect(await screen.findByText(/原录音无法播放/)).toBeVisible();
    await user.click(choice(1, "提问"));
    await user.click(button);
    expect(await screen.findByRole("button", { name: "暂停完整录音" })).toBeEnabled();
    expect(choice(1, "提问")).toBeChecked();
    expect(recording).toHaveBeenCalledTimes(2);
  });
});
