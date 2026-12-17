// @vitest-environment jsdom
import React from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Gallery from "@/app/(workspace)/templates/page";
import Editor from "@/app/(workspace)/resumes/[id]/page";
import Create from "@/app/(workspace)/resumes/new/page";
import Documents from "@/app/(workspace)/resumes/page";
import {
  defaults,
  SAMPLE_RESUME_CONTENT,
  type DocumentRecord,
} from "@/components/resumes/templates";

const nav = vi.hoisted(() => ({ params: new URLSearchParams(), push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => nav,
  useParams: () => ({ id: "r" }),
  useSearchParams: () => nav.params,
}));
vi.mock("next/link", () => ({
  default: (props: React.ComponentProps<"a">) => <a {...props} />,
}));

const job = { id: "j", title: "研发", company: "澄海" };
const record: DocumentRecord = {
  id: "r",
  title: "校招简历",
  version: 5,
  content_json: SAMPLE_RESUME_CONTENT,
  target_job_id: null,
  template_id: "atelier-clean",
  style_config: defaults,
  is_primary: false,
  updated_at: "2026-01-01",
  pending_suggestions: [],
};
const writes: { path: string; body: unknown }[] = [];
const reply = (data: unknown) => new Response(JSON.stringify({ data }));
function mockApi(
  handler?: (path: string, body: unknown) => Response | Promise<Response> | undefined,
) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = url.replace("/api/v1", "");
      const body = typeof init?.body === "string" ? JSON.parse(init.body) : init?.body;
      if (init?.method && init.method !== "GET") writes.push({ path, body });
      const result = handler?.(path, body);
      if (result) return result;
      if (path === "/jobs/j") return reply(job);
      if (path.startsWith("/jobs?")) return reply({ items: [job], total: 1 });
      if (path === "/resumes") return reply(body ? record : [record]);
      if (path === "/resumes/r") return reply(body ? { ...record, ...body, version: 6 } : record);
      throw Error(path);
    }),
  );
}
const click = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));
const change = (name: string, value: string) =>
  fireEvent.change(screen.getByLabelText(name), { target: { value } });
beforeEach(() => {
  mockApi();
});
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  writes.length = 0;
  nav.params = new URLSearchParams();
});

describe("简历与模板", () => {
  it("筛选版式，在完整预览中保留目标岗位", () => {
    nav.params.set("job_id", "j");
    render(<Gallery />);
    expect(screen.getAllByRole("button", { name: "完整预览" })).toHaveLength(6);
    click("设计创意");
    expect(screen.getAllByRole("button", { name: "完整预览" })).toHaveLength(2);
    click("预览瑞士编辑");
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByRole("link", { name: "用此模板创建" })).toHaveAttribute(
      "href",
      "/resumes/new?template=swiss-editorial&job_id=j",
    );
    fireEvent.keyDown(dialog, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
  });
  it.each([false, true])("建稿仅在主动选择后填充示例 %s", async (sample) => {
    nav.params = new URLSearchParams("template=pine-banner&job_id=j");
    render(<Create />);
    await screen.findByText("澄海 · 研发");
    change("标题", "  研发简历 ");
    if (sample) fireEvent.click(screen.getByRole("checkbox"));
    click(sample ? "从示例开始" : "创建空白简历");
    await waitFor(() => expect(nav.replace).toHaveBeenCalledWith("/resumes/r"));
    expect(writes[0].body).toEqual({
      title: "研发简历",
      template_id: "pine-banner",
      target_job_id: "j",
      ...(sample ? { content_json: SAMPLE_RESUME_CONTENT } : {}),
    });
  });
  it("按岗位定制时打开副本并保留原稿", async () => {
    nav.params.set("job_id", "j");
    mockApi((path) =>
      path.endsWith("create-tailored-copy") ? reply({ resume: { id: "copy" } }) : undefined,
    );
    render(<Documents />);
    fireEvent.click(await screen.findByRole("button", { name: "创建定制副本" }));
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/resumes/copy?review=1"));
    expect(writes).toEqual([{ path: "/resumes/r/create-tailored-copy", body: { job_id: "j" } }]);
  });
  it("搜索、确认删除，提交导入时保留上传文件", async () => {
    mockApi((path) => (path.endsWith("import") ? reply({ id: "file" }) : undefined));
    render(<Documents />);
    await screen.findByText("校招简历");
    change("查找简历", "无结果");
    click("清除筛选");
    click("删除 校招简历");
    expect(writes).toHaveLength(0);
    click("确认删除");
    await screen.findByText("准备第一份简历");
    const file = new File(["简历"], "resume.txt");
    fireEvent.change(screen.getByLabelText("选择简历文件"), { target: { files: [file] } });
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/resumes/file"));
    expect((writes[1].body as FormData).get("file")).toBe(file);
  });
});

async function openEditor() {
  render(<Editor />);
  await screen.findByLabelText("简历标题");
  await screen.findByText("澄海 · 研发");
}

describe("编辑简历", () => {
  it("保留成果编号并提交版式、顺序和版本号", async () => {
    await openEditor();
    click("下移教育背景");
    click(/^实习经历/);
    change("成果 1", "构建测试管线");
    click("排版");
    change("简历模板", "compact-tech");
    click("保存");
    await screen.findByText(/已保存 · v6/);
    const item = structuredClone(SAMPLE_RESUME_CONTENT);
    item.section_order = ["internships", "education", "projects", "skills", "awards"];
    item.internships[0].bullets[0].text = "构建测试管线";
    expect(writes[0].body).toEqual({
      template_id: "compact-tech",
      expected_version: 5,
      content_json: item,
    });
  });
  it("保存过程中继续输入后，以新版本提交剩余差异", async () => {
    let finish!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => {
      finish = resolve;
    });
    mockApi((path, body) =>
      path === "/resumes/r" && body && writes.length === 1 ? pending : undefined,
    );
    await openEditor();
    change("简历标题", "甲");
    click("保存");
    change("简历标题", "乙");
    finish(reply({ ...record, title: "甲", version: 6 }));
    await waitFor(() => expect(writes).toHaveLength(2));
    expect(writes[1].body).toEqual({ title: "乙", expected_version: 6 });
    expect(screen.getByLabelText("简历标题")).toHaveValue("乙");
  });
  it("服务端版本冲突时保留本地输入并中止导出", async () => {
    mockApi((path, body) =>
      path === "/resumes/r" && body
        ? new Response(JSON.stringify({ message: "版本冲突" }), { status: 409 })
        : undefined,
    );
    await openEditor();
    change("简历标题", "未同步");
    click("导出 PDF");
    await screen.findByText("版本冲突");
    expect(screen.getByLabelText("简历标题")).toHaveValue("未同步");
    expect(writes).toHaveLength(1);
    vi.spyOn(window, "confirm").mockReturnValue(true);
    click("重新加载最新版本");
    await waitFor(() => expect(screen.getByLabelText("简历标题")).toHaveValue(record.title));
  });
  it("按保存后的版本恢复，展示恢复后的标题和版式", async () => {
    mockApi((path) => {
      if (path.endsWith("/revisions"))
        return reply([
          { ...record, id: "old", title: "第一版", version: 1, change_summary: "创建简历" },
        ]);
      if (path.endsWith("/restore"))
        return reply({ ...record, version: 7, title: "第一版", template_id: "academic-minimal" });
    });
    await openEditor();
    vi.spyOn(window, "confirm").mockReturnValue(true);
    change("简历标题", "新稿");
    click("版本历史");
    fireEvent.click(await screen.findByText(/v1 · 创建简历/));
    click("恢复至 v1");
    await screen.findByText(/已保存 · v7/);
    expect(writes[1]).toEqual({
      path: "/resumes/r/revisions/old/restore",
      body: { expected_version: 6 },
    });
    expect(screen.getByLabelText("简历标题")).toHaveValue("第一版");
    click("排版");
    expect(screen.getByLabelText("简历模板")).toHaveValue("academic-minimal");
  });
  it("将选中成果转换成后端路径，保留依据并采纳编辑稿", async () => {
    const text = SAMPLE_RESUME_CONTENT.projects[0].bullets[0].text;
    const suggestion = {
      id: "s",
      original_text: text,
      reason: "强调结果",
      suggested_text: "加入故障恢复",
      evidence_source: { quote: "技术文档中的记录", type: "library" },
    };
    mockApi((path) => {
      if (path.endsWith("/ai-review"))
        return reply({ summary_note: "建议改进", suggestions: [suggestion] });
      if (path.endsWith("/decide")) return reply({ resume: { ...record, version: 6 } });
    });
    await openEditor();
    click(text);
    change("改写风格", "concise");
    click("改写选中成果");
    await screen.findByText(/技术文档中的记录/);
    expect(writes[0].body).toMatchObject({
      mode: "rewrite_bullet",
      section_path: "/projects/0/bullets/0/text",
      style: "concise",
    });
    change("建议改写", "实现故障恢复");
    click("采纳修改稿");
    await screen.findByText(/已保存 · v6/);
    expect(writes[1]).toEqual({
      path: "/resumes/r/suggestions/s/decide",
      body: { action: "accept", edited_text: "实现故障恢复" },
    });
    expect(screen.queryByText("强调结果")).toBeNull();
  });
  it("对照粘贴的岗位、加入准备清单并标示备用文稿", async () => {
    const gap = { jd_requirement: "Redis", topic_key: "redis.cache", advice: "练习缓存" };
    mockApi((path) => {
      if (path.endsWith("/jd-match"))
        return reply({
          summary_note: "对照完成",
          matched: [],
          needs_clarification: [],
          real_gaps: [gap],
        });
      if (path.endsWith("/prepare")) return reply({ created: true });
      if (path.endsWith("/pitch"))
        return reply({ elevator_pitch_30s: "您好", key_highlights: [], used_fallback: true });
    });
    await openEditor();
    click("岗位对照");
    const raw = "负责维护 Redis 缓存集群，定位客户端性能瓶颈，并参与日常运维和监控";
    change("粘贴职位描述（至少 30 字）", raw);
    click("分析匹配度");
    await screen.findByText("练习缓存");
    click("加入准备清单");
    await screen.findByText("已加入准备清单");
    click("生成文稿");
    await screen.findByText(/备用范文/);
    expect(writes.map((w) => w.body)).toEqual([
      { raw_jd_text: raw },
      { jd_requirement: "Redis", topic_key: "redis.cache" },
      { style: "technical", raw_jd_text: raw },
    ]);
  });
});

it("切换字号后预览同步更新，并在导出前完成保存", async () => {
  const clickLink = vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
  vi.stubGlobal(
    "URL",
    class extends URL {
      static createObjectURL() {
        return "blob:resume";
      }
      static revokeObjectURL() {}
    },
  );
  mockApi((path) => (path.endsWith("export-pdf") ? new Response("%PDF-") : undefined));
  await openEditor();
  click("排版");
  fireEvent.change(screen.getByRole("slider", { name: /字号/ }), { target: { value: "13" } });
  expect(
    document.getElementById("resume-paper")?.style.getPropertyValue("--resume-font-size"),
  ).toBe("13pt");
  click("导出 PDF");
  await waitFor(() => expect(clickLink).toHaveBeenCalledOnce());
  expect(writes.map((w) => w.path)).toEqual(["/resumes/r", "/resumes/r/export-pdf"]);
});
