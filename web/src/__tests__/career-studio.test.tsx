// @vitest-environment jsdom
import type { ReactNode } from "react";
import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import SchedulePage from "@/app/(workspace)/schedule/page";
import OffersPage from "@/app/(workspace)/offers/page";
import SprintPage from "@/app/(workspace)/sprint/[applicationId]/page";
import JobsPage from "@/app/(workspace)/jobs/page";
import BoardPage from "@/app/(workspace)/board/page";

vi.mock("next/link", () => ({
  default: ({ children, href }: { children: ReactNode; href: string }) => (
    <a href={href}>{children}</a>
  ),
}));
vi.mock("next/navigation", () => ({
  useParams: () => ({ applicationId: "app1" }),
  useSearchParams: () => new URLSearchParams(window.location.search),
}));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  window.history.replaceState(null, "", "/");
});
const job = {
  id: "job1",
  company: "青山",
  title: "前端工程师",
  role_category: "frontend",
  employment_type: "full_time",
  raw_text: "负责维护设计系统",
  parsed_requirements: [],
};
const card = {
  id: "app1",
  job_id: "job1",
  company: job.company,
  title: job.title,
  stage: "wishlist",
  position_order: 0,
  employment_type: "full_time",
};
const board = {
  columns: [
    { id: "wishlist", title: "待投递", stages: ["wishlist"], items: [card] },
  ],
  metrics: {
    total: 1,
    active: 1,
    offers: 0,
    interviewed: 0,
    interview_rate: 0,
  },
};
function response(data: unknown, status = 200, code = 0, message = "") {
  return new Response(JSON.stringify({ data, code, message }), { status });
}
function mockApi(
  handle: (path: string, method: string, data: unknown) => Response | Promise<Response>,
) {
  const requests: { path: string; method: string; data: unknown }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: string, init: RequestInit = {}) => {
      const path = input.replace("/api/v1", "");
      const method = init.method ?? "GET";
      const data = init.body ? JSON.parse(String(init.body)) : undefined;
      requests.push({ path, method, data });
      return handle(path, method, data);
    }),
  );
  return requests;
}
const click = (name: string) =>
  fireEvent.click(screen.getByRole("button", { name }));
const fill = (label: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

const targetJob = { ...job, id: "b1afb043-dbca-46f9-8277-fae078deff90", title: "后台开发" };
function setupJobLink(detail: () => Response) {
  window.history.replaceState(null, "", "/jobs?source=search&job_id=" + targetJob.id);
  return mockApi((path) => {
    if (path === "/applications/board") return response(board);
    if (path === "/jobs/" + targetJob.id) return detail();
    if (path.startsWith("/jobs?")) return response({ items: [job], total: 20 });
    throw new Error(path);
  });
}

it("搜索直达其他页的岗位，同页切换到当前页岗位时只选中目标", async () => {
  const requests = setupJobLink(() => response(targetJob));
  const view = render(<JobsPage />);
  expect(await screen.findByRole("heading", { name: targetJob.title })).toBeVisible();
  expect(screen.getByRole("button", { name: /后台开发/ })).toHaveAttribute("aria-pressed", "true");
  expect(screen.getByText("定制简历")).toHaveAttribute("href", "/resumes?job_id=" + targetJob.id);
  window.history.pushState(null, "", "/jobs?job_id=job1");
  view.rerender(<JobsPage />);
  expect(screen.getByRole("heading", { name: job.title })).toBeVisible();
  expect(screen.queryByText(targetJob.title)).not.toBeInTheDocument();
  expect(requests.filter((r) => r.path.startsWith("/jobs/"))).toEqual([
    { method: "GET", path: "/jobs/" + targetJob.id, data: undefined },
  ]);
});

it.each([
  ["岗位已删除", () => response(null, 404, 40401, "岗位已删除")],
  ["后台任务", () => response({ id: targetJob.id, job_type: "resume", status: "running" })],
  ["结果编号不一致", () => response(job)],
] as const)("搜索链接遇到%s时，不回退到列表首项或显示其操作", async (_, detail) => {
  setupJobLink(detail);
  const view = render(<JobsPage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("岗位");
  expect(screen.queryByRole("heading", { name: job.title })).not.toBeInTheDocument();
  expect(screen.queryByText("定制简历")).not.toBeInTheDocument();
  expect(screen.queryByLabelText("删除岗位")).not.toBeInTheDocument();
  click("返回全部岗位");
  expect(window.location.search).toBe("?source=search");
  view.rerender(<JobsPage />);
  expect(await screen.findByRole("heading", { name: job.title })).toBeVisible();
});

it.each(["手动填写", "粘贴"])("%s提交期间锁定草稿，失败后保留内容并恢复编辑", async (mode) => {
  let finish!: (response: Response) => void;
  const pending = new Promise<Response>((resolve) => {
    finish = resolve;
  });
  const requests = mockApi((path, method) => {
    if (path === "/applications/board") return response({ columns: [] });
    return method === "POST" ? pending : response({ items: [], total: 0 });
  });
  render(<JobsPage />);
  await screen.findByText("添加首个岗位");
  click("收集岗位");
  const manual = mode === "手动填写";
  if (manual) {
    click(mode);
    fill("公司", job.company);
    fill("职位", job.title);
    click("添加要求");
    fill("要求 1", "熟悉 React");
    fill("技能 1", "React");
  }
  const raw = job.raw_text.repeat(5);
  fill(/岗位描述/, raw);
  click(manual ? "保存岗位" : "解析并保存");
  const description = screen.getByLabelText(/岗位描述/);
  expect(description).toBeDisabled();
  if (manual) {
    expect(screen.getByLabelText("职位")).toBeDisabled();
    expect(screen.getByLabelText("要求 1")).toBeDisabled();
    expect(screen.getByRole("button", { name: "添加要求" })).toBeDisabled();
  }
  finish(response(null, 400, 40001, "提交失败，请修改后重试"));
  await screen.findByRole("alert");
  expect(description).toHaveValue(raw);
  expect(description).toBeEnabled();
  if (manual) expect(screen.getByLabelText("职位")).toHaveValue(job.title);
  expect(requests.filter((r) => r.method === "POST")).toHaveLength(1);
});

it("新增岗位，保存要求并把对应岗位加入看板", async () => {
  let added = false;
  const requests = mockApi((path) => {
    if (path === "/applications/board") return response({ columns: [] });
    if (path === "/applications") return response(card, 201);
    if (path === "/jobs") {
      added = true;
      return response(job, 201);
    }
    return response({ items: added ? [job] : [], total: added ? 1 : 0 });
  });
  render(<JobsPage />);
  await screen.findByText("添加首个岗位");
  click("收集岗位");
  click("手动填写");
  fill("公司", job.company);
  fill("职位", job.title);
  fill(/岗位描述/, job.raw_text);
  click("添加要求");
  fill("要求 1", "熟悉 React");
  fill("技能 1", "React");
  click("保存岗位");
  await screen.findByText("加入看板");
  expect(requests.find((r) => r.path === "/jobs")).toMatchObject({
    method: "POST",
    data: {
      company: job.company,
      raw_text: job.raw_text,
      parsed_requirements: [
        {
          text: "熟悉 React",
          skill_tag: "React",
          type: "skill",
          must_have: true,
        },
      ],
    },
  });
  expect(screen.getByText("定制简历")).toHaveAttribute(
    "href",
    "/resumes?job_id=job1",
  );
  click("加入看板");
  expect(await screen.findByText("针对岗位模拟")).toHaveAttribute(
    "href",
    "/interviews?application_id=app1",
  );
  expect(requests.find((r) => r.path === "/applications")?.data).toEqual({
    job_id: "job1",
    stage: "wishlist",
  });
});

it("解析建议先供核对，确认后只提交改动字段", async () => {
  const requests = mockApi((path) =>
    path === "/applications/board"
      ? response(board)
      : path === "/jobs/job1"
        ? response({ ...job, city: "深圳" })
        : path.endsWith("reparse")
          ? response({ proposed_changes: { city: "深圳" } })
          : response({ items: [job], total: 1 }),
  );
  render(<JobsPage />);
  await screen.findByText("编辑");
  click("编辑");
  click("重新解析");
  await screen.findByText("填入表单，保存后生效");
  expect(screen.getByLabelText("城市")).toHaveValue("");
  expect(requests.some((r) => r.method === "PATCH")).toBe(false);
  click("填入表单，保存后生效");
  click("保存岗位");
  await screen.findByText("岗位已保存");
  expect(requests.find((r) => r.method === "PATCH")).toEqual({
    path: "/jobs/job1",
    method: "PATCH",
    data: { city: "深圳" },
  });
});

it("窄屏优先显示有记录的阶段，也可手动切回拖放看板", async () => {
  vi.stubGlobal("matchMedia", () => ({ matches: true }));
  mockApi(() =>
    response({
      ...board,
      columns: [
        { id: "applied", title: "投递中", stages: ["applied"], items: [] },
        ...board.columns,
      ],
    }),
  );
  render(<BoardPage />);
  await screen.findByText("青山");
  expect(screen.getByRole("button", { name: "列表" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(screen.queryByText("拖放投递卡片到这里")).toBeNull();
  click("看板");
  expect(screen.getByText("拖放投递卡片到这里")).toBeInTheDocument();
});
it("修改投递阶段失败后可重试，成功时提示排期并关联投递", async () => {
  let failure = true;
  const requests = mockApi((path) =>
    path.endsWith("/move")
      ? failure
        ? response(null, 500, 50001, "保存失败")
        : response({ suggest_schedule: true })
      : response(board),
  );
  render(<BoardPage />);
  await screen.findByText("青山");
  click("列表");
  fill("青山 投递阶段", "interview_1");
  expect(await screen.findByRole("alert")).toHaveTextContent("保存失败");
  expect(screen.getByLabelText("青山 投递阶段")).toHaveValue("wishlist");
  failure = false;
  fill("青山 投递阶段", "interview_1");
  await screen.findByRole("dialog", { name: "安排下一场面试" });
  expect(requests.filter((r) => r.method === "PATCH")).toHaveLength(2);
  expect(requests.find((r) => r.method === "PATCH")).toEqual({
    path: "/applications/app1/move",
    method: "PATCH",
    data: { target_stage: "interview_1", target_order: 0 },
  });
  expect(screen.getAllByText("安排日程").at(-1)).toHaveAttribute(
    "href",
    "/schedule?application_id=app1",
  );
});

it("投递卡保存所用简历、备注和带时区的截止时间", async () => {
  const requests = mockApi((path) =>
    path === "/resumes"
      ? response([{ id: "cv", title: "技术简历", version: 2 }])
      : response(board),
  );
  render(<BoardPage />);
  fireEvent.click(await screen.findByText("青山"));
  await screen.findByText("技术简历 · v2");
  fill("投递简历", "cv");
  fill("跟进记录", "已联系");
  fill("截止时间", "2027-08-04T10:30");
  click("保存记录");
  await screen.findByText("已保存投递记录");
  expect(requests.find((r) => r.method === "PATCH")?.data).toEqual({
    resume_id: "cv",
    expected_resume_version: 2,
    notes: "已联系",
    deadline_at: new Date("2027-08-04T10:30").toISOString(),
  });
});

const submitted = {
  ...card,
  resume_id: "cv",
  resume_revision_id: "sent",
  resume_version: 2,
  resume_title: "春招简历",
  latest_resume_version: 4,
};

function withResume(item: Record<string, unknown> = submitted) {
  return { ...board, columns: [{ ...board.columns[0], items: [item] }] };
}

it("编辑跟进记录保留固定版本，即便后来简历已改名", async () => {
  const requests = mockApi((path) =>
    path === "/resumes"
      ? response([{ id: "cv", title: "最新稿", version: 4 }])
      : response(withResume()),
  );
  render(<BoardPage />);
  await screen.findByText("春招简历 · 固定 v2 · 编辑稿 v4");
  fireEvent.click(screen.getByText("青山"));
  expect(await screen.findByLabelText("投递简历")).toHaveDisplayValue("保留春招简历 · 固定 v2");
  fill("跟进记录", "约好下周二面试");
  click("保存记录");
  await screen.findByText("已保存投递记录");
  expect(requests.find((r) => r.method === "PATCH")?.data).toEqual({
    notes: "约好下周二面试",
    deadline_at: null,
  });
});

it.each([
  { label: "未关联", item: card },
  { label: "版本未确认", item: { ...submitted, resume_revision_id: null, resume_version: null } },
])("简历列表加载失败也能保存跟进记录，保留$label状态", async ({ item }) => {
  const requests = mockApi((path) =>
    path === "/resumes"
      ? response(null, 500, 50001, "简历列表加载失败")
      : response(withResume(item)),
  );
  render(<BoardPage />);
  fireEvent.click(await screen.findByText("青山"));
  await screen.findByText("简历列表加载失败");
  fill("跟进记录", "已发邮件");
  click("保存记录");
  await screen.findByText("已保存投递记录");
  expect(requests.find((r) => r.method === "PATCH")?.data).toEqual({
    notes: "已发邮件",
    deadline_at: null,
  });
});

it("看板按投递时的模板和样式预览，关闭后仍可继续填表", async () => {
  const requests = mockApi((path) => {
    if (path === "/resumes") return response([{ id: "cv", title: "最新稿", version: 4 }]);
    if (path === "/resumes/cv/revisions")
      return response([{
        id: "sent",
        version: 2,
        content_json: { basics: { name: "原内容" } },
        template_id: "pine-banner",
        style_config: { accent_color: "#003322" },
      }]);
    return response(withResume());
  });
  render(<BoardPage />);
  fireEvent.click(await screen.findByText("青山"));
  await screen.findByLabelText("投递简历");
  fill("跟进记录", "待回访");
  click("查看投递版 春招简历 · 固定 v2");
  const paper = (await screen.findByText("原内容")).closest("article");
  expect(paper).toHaveAttribute("data-template", "pine-banner");
  expect(paper?.style.getPropertyValue("--accent")).toBe("#003322");
  fireEvent.keyDown(screen.getByRole("dialog", { name: /只读预览/ }), { key: "Escape" });
  expect(screen.queryByText("原内容")).toBeNull();
  expect(screen.getByLabelText("跟进记录")).toHaveValue("待回访");
  expect(requests.every((r) => r.method === "GET")).toBe(true);
});

it("旧投递没有版本凭据，主动确认后才关联当前稿", async () => {
  const legacy = { ...submitted, resume_revision_id: null, resume_version: null };
  const requests = mockApi((path) =>
    path === "/resumes"
      ? response([{ id: "cv", title: "春招简历", version: 4 }])
      : response(withResume(legacy)),
  );
  render(<BoardPage />);
  await screen.findByText("春招简历 · 版本未确认");
  fireEvent.click(screen.getByText("青山"));
  expect(await screen.findByLabelText("投递简历")).toHaveDisplayValue("保留春招简历 · 版本未确认");
  expect(screen.queryByRole("button", { name: /查看投递版/ })).toBeNull();
  fill("投递简历", "cv");
  click("保存记录");
  await screen.findByText("已保存投递记录");
  expect(requests.find((r) => r.method === "PATCH")?.data).toMatchObject({
    resume_id: "cv", expected_resume_version: 4,
  });
});

it("换版发生冲突时刷新候选、保留备注，重新选择后才能再次提交", async () => {
  let version = 4;
  const requests = mockApi((path, method) => {
    if (path === "/resumes") return response([{ id: "cv", title: "最新稿", version }]);
    if (method === "PATCH" && version === 4) {
      version++;
      return response(null, 409, 40902, "简历已更新，请刷新后重新确认投递版本");
    }
    return response(withResume());
  });
  render(<BoardPage />);
  fireEvent.click(await screen.findByText("青山"));
  await screen.findByText("改用最新稿 · v4");
  fill("投递简历", "cv");
  fill("跟进记录", "下周再讨论");
  fill("截止时间", "2027-08-04T10:30");
  click("保存记录");
  await screen.findByText("改用最新稿 · v5");
  expect(screen.getByText("编辑稿 v5")).toHaveAttribute("href", "/resumes/cv");
  expect(screen.getByRole("alert")).toHaveTextContent("简历已更新");
  expect(screen.getByLabelText("跟进记录")).toHaveValue("下周再讨论");
  expect(screen.getByLabelText("截止时间")).toHaveValue("2027-08-04T10:30");
  expect(screen.getByRole("button", { name: "保存记录" })).toBeDisabled();
  fill("投递简历", "cv");
  click("保存记录");
  await screen.findByText("已保存投递记录");
  const attempts = requests.filter((r) => r.method === "PATCH");
  expect(attempts).toHaveLength(2);
  expect(attempts[0].data).toMatchObject({ resume_id: "cv", expected_resume_version: 4 });
  expect(attempts[1].data).toMatchObject({
    resume_id: "cv",
    expected_resume_version: 5,
    notes: "下周再讨论",
    deadline_at: new Date("2027-08-04T10:30").toISOString(),
  });
});

it("解除简历关联只传空 ID，即使旧简历已不在列表", async () => {
  const requests = mockApi((path) =>
    path === "/resumes" ? response([]) : response(withResume()),
  );
  render(<BoardPage />);
  fireEvent.click(await screen.findByText("青山"));
  expect(await screen.findByLabelText("投递简历")).toHaveDisplayValue("保留春招简历 · 固定 v2");
  fill("投递简历", "");
  click("保存记录");
  await screen.findByText("已保存投递记录");
  expect(requests.find((r) => r.method === "PATCH")?.data).toEqual({
    resume_id: null, notes: null, deadline_at: null,
  });
});

it.each([true, false])("岗位页按快照 ID 和版本只读展示，不用编辑稿替代 %s", async (available) => {
  const requests = mockApi((path) => {
    if (path === "/applications/board") return response(withResume());
    if (path === "/resumes/cv/revisions")
      return response([
        { id: "wrong", version: 2, content_json: { basics: { name: "错误简历" } } },
        { id: "latest", version: 4, content_json: { basics: { name: "新内容" } } },
        { id: "sent", version: available ? 2 : 3, content_json: { basics: { name: "原内容" } } },
      ]);
    return response({ items: [job], total: 1 });
  });
  render(<JobsPage />);
  await screen.findByText("编辑稿 v4");
  expect(screen.getByText("编辑稿 v4")).toHaveAttribute("href", "/resumes/cv");
  expect(requests.some((r) => r.path.includes("/revisions"))).toBe(false);
  click("查看投递版 春招简历 · 固定 v2");
  await screen.findByText(available ? "原内容" : "找不到对应的投递版本，请刷新后重试。");
  expect(screen.queryByText("新内容")).toBeNull();
  expect(screen.queryByText("错误简历")).toBeNull();
  expect(requests.every((r) => r.method === "GET")).toBe(true);
});

const interval = {
  start_at: "2027-09-01T04:00:00.000Z",
  end_at: "2027-09-01T05:00:00.000Z",
};
it.each([true, false])(
  "日程冲突后，按用户选择保存并明确是否允许重叠 %s",
  async (force) => {
    window.history.replaceState(null, "", "/schedule?application_id=app1");
    let attempts = 0;
    const requests = mockApi((path, method) => {
      if (path === "/applications/board") return response(board);
      if (method === "GET") return response([]);
      if (!attempts++)
        return response(
          {
            conflicting_events: [{ id: "old", title: "青山二面", ...interval }],
            next_available: interval,
          },
          409,
          40901,
          "时间冲突",
        );
      return response({}, 201);
    });
    render(<SchedulePage />);
    await screen.findByRole("dialog", { name: "安排日程" });
    expect(screen.getByLabelText("关联投递")).toHaveValue("app1");
    fill("标题", "产品初面");
    click("保存日程");
    expect(await screen.findByRole("alert")).toHaveTextContent("青山二面");
    if (force) click("仍按原时间保存");
    else {
      fireEvent.click(screen.getByRole("button", { name: /改到/ }));
      click("保存日程");
    }
    await screen.findByText("日程已保存");
    expect(window.location.search).toBe("");
    const writes = requests.filter((r) => r.method === "POST");
    expect(writes).toHaveLength(2);
    expect(writes[0].data).toMatchObject({
      application_id: "app1",
      force_overlap: false,
      title: "产品初面",
    });
    expect(writes[1].data).toEqual({
      ...(writes[0].data as object),
      ...(force ? {} : interval),
      force_overlap: force,
    });
  },
);

it("周视图请求七天，日程编辑可以清空投递关联", async () => {
  const requests = mockApi((path) =>
    path === "/applications/board"
      ? response(board)
      : response([
          {
            ...interval,
            id: "e1",
            application_id: "app1",
            title: "会议",
            event_type: "interview",
            status: "upcoming",
            location_or_link: "https://example.org",
          },
        ]),
  );
  render(<SchedulePage />);
  click("周");
  await screen.findByText("会议");
  const range = new URL(
    requests.filter((r) => r.path.startsWith("/schedules?")).at(-1)!.path,
    "https://example.org",
  ).searchParams;
  const from = new Date(range.get("from")!);
  from.setDate(from.getDate() + 7);
  expect(from.toISOString()).toBe(range.get("to"));
  expect(screen.getByText("模拟面试")).toHaveAttribute(
    "href",
    "/interviews?application_id=app1",
  );
  fireEvent.click(screen.getByText("会议"));
  fill("关联投递", "");
  fill("状态", "completed");
  click("保存日程");
  await screen.findByText("日程已保存");
  expect(requests.find((r) => r.method === "PATCH")).toMatchObject({
    path: "/schedules/e1",
    data: { status: "completed", application_id: null },
  });
});

const weights = { compensation: 35, growth: 25, wlb: 20, team: 10, brand: 10 };
it("保存月薪、薪资月数与主观评分时使用数值", async () => {
  const requests = mockApi(() => response({ items: [], weights }));
  render(<OffersPage />);
  click("录入 Offer");
  fill("公司", "青山");
  fill("职位", "工程师");
  fill("月薪（千元）", "24.5");
  fill("薪资月数", "13");
  fill("成长空间", "82");
  click("保存 Offer");
  await screen.findByText("已录入 Offer");
  expect(requests.find((r) => r.method === "POST")).toMatchObject({
    path: "/offers",
    data: {
      company: "青山",
      base_monthly_k: 24.5,
      months: 13,
      growth_score: 82,
    },
  });
});

it("分析使用未保存的权重，保留规则测算标记，确认后持久化", async () => {
  const item = {
    id: "a",
    role: "产品设计",
    company: "青山",
    base_monthly_k: 20,
    months: 12,
    sign_on_k: 0,
    equity_annual_k: 0,
    annual_cash_k: 240,
    first_year_total_k: 240,
    weighted_score: 90,
  };
  const requests = mockApi((path) =>
    path.endsWith("compare-ai")
      ? response({
          used_fallback: true,
          recommended_company: "青山",
          summary: "根据权重计算",
          tradeoffs: ["核对绩效"],
          negotiation_tips: ["确认签字费"],
        })
      : response({
          items: [item, { ...item, id: "b", company: "海岸" }],
          weights,
        }),
  );
  render(<OffersPage />);
  await screen.findByText("综合排序");
  fill("工作节奏权重", "75");
  fill("还有哪些顾虑？", "少加班");
  click("按当前权重分析取舍");
  await screen.findByText("规则测算");
  expect(requests.find((r) => r.method === "POST")?.data).toEqual({
    weights: { ...weights, wlb: 75 },
    priority_note: "少加班",
  });
  expect(requests.some((r) => r.method === "PUT")).toBe(false);
  click("保存权重并重新排序");
  await screen.findByText("权重已保存，排序已更新");
  expect(requests.find((r) => r.method === "PUT")).toMatchObject({
    path: "/offers/weights",
    data: { ...weights, wlb: 75 },
  });
});

it("仅首次生成时显示入口，生成后能展开提纲和定向练习", async () => {
  const requests = mockApi((path, method) =>
    method === "GET"
      ? response(null, 404, 40401, "该投递还没有生成突击包")
      : response({
          content: {
            company: "青山",
            job_title: "后端",
            generated_at: interval.start_at,
            top_questions: [
              {
                topic_label: "索引",
                topic_key: "db.index",
                question_text: "怎样选择索引？",
                answer_skeleton: ["分析查询条件"],
              },
            ],
            rescue_cards: [],
            resume_metrics: [],
            reverse_questions: ["技术栈是什么？"],
          },
        }),
  );
  render(<SprintPage />);
  await screen.findByText("生成冲刺包");
  expect(requests.some((r) => r.method === "POST")).toBe(false);
  click("生成冲刺包");
  await screen.findByText("怎样选择索引？");
  click("展开全部提纲");
  expect(screen.getByText("分析查询条件").closest("details")).toHaveAttribute(
    "open",
  );
  expect(screen.getByText("单独练习这个考点")).toHaveAttribute(
    "href",
    "/interviews?application_id=app1&focus=db.index",
  );
  expect(requests.at(-1)?.path).toBe("/sprint/app1/generate");
});

it("无权读取投递时不会误显示生成按钮", async () => {
  mockApi(() => response(null, 404, 40401, "投递记录不存在"));
  render(<SprintPage />);
  expect(await screen.findByRole("alert")).toHaveTextContent("投递记录不存在");
  expect(screen.queryByText("生成冲刺包")).toBeNull();
});

it("重复收录的岗位在首屏外也可确认，搜索延迟不会替换删除目标", async () => {
  const elsewhere = { ...job, id: "outside", title: "移动开发", cached: true };
  const requests = mockApi((path) => {
    if (path === "/jobs/parse") return response(elsewhere);
    if (path === "/applications/board") return response(board);
    return response({ items: [job], total: 15 });
  });
  render(<JobsPage />);
  await screen.findByText("编辑");
  click("收集岗位");
  click("招聘链接");
  fireEvent.change(screen.getByRole("textbox", { name: "招聘链接" }), {
    target: { value: "https://jobs.example.org/2" },
  });
  click("解析并保存");
  await screen.findByRole("heading", { name: "移动开发" });
  await waitFor(() =>
    expect(screen.getByRole("button", { name: "删除岗位" })).toBeEnabled(),
  );
  fill("搜索岗位", "青山");
  click("删除岗位");
  expect(screen.getByRole("dialog")).toHaveAccessibleName(/移动开发/);
  await new Promise((resolve) => setTimeout(resolve, 300));
  click("确认删除");
  await screen.findByText("已删除岗位");
  expect(requests.find((r) => r.method === "DELETE")?.path).toBe(
    "/jobs/outside",
  );
});
