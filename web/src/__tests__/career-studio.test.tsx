// @vitest-environment jsdom
import type { ReactNode } from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import JobsPage from "@/app/(workspace)/jobs/page";
import BoardPage from "@/app/(workspace)/board/page";

vi.mock("next/link", () => ({
  default: ({ children, href }: { children: ReactNode; href: string }) => <a href={href}>{children}</a>,
}));
vi.mock("next/navigation", () => ({ useParams: () => ({ applicationId: "app1" }) }));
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
  columns: [{ id: "wishlist", title: "待投递", stages: ["wishlist"], items: [card] }],
  metrics: { total: 1, active: 1, offers: 0, interviewed: 0, interview_rate: 0 },
};
function response(data: unknown, status = 200, code = 0, message = "") {
  return new Response(JSON.stringify({ data, code, message }), { status });
}
function mockApi(handle: (path: string, method: string, data: unknown) => Response) {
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
const click = (name: string) => fireEvent.click(screen.getByRole("button", { name }));
const fill = (label: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } });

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
      parsed_requirements: [{ text: "熟悉 React", skill_tag: "React", type: "skill", must_have: true }],
    },
  });
  expect(screen.getByText("定制简历")).toHaveAttribute("href", "/resumes?job_id=job1");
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
  expect(screen.getAllByText("安排日程").at(-1)).toHaveAttribute("href", "/schedule?application_id=app1");
});

it("投递卡保存所用简历、备注和带时区的截止时间", async () => {
  const requests = mockApi((path) =>
    path === "/resumes" ? response([{ id: "cv", title: "技术简历", version: 2 }]) : response(board),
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
    notes: "已联系",
    deadline_at: new Date("2027-08-04T10:30").toISOString(),
  });
});
