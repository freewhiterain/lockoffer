import "../instrumentation-client";
// @vitest-environment jsdom
import React from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Gallery from "@/app/(workspace)/templates/page";
import Editor from "@/app/(workspace)/resumes/[id]/page";
import Create from "@/app/(workspace)/resumes/new/page";
import Documents from "@/app/(workspace)/resumes/page";
import AppShell from "@/components/shell/AppShell";
import { clearAuthSession, saveAuthSession } from "@/lib/auth";
import {
  defaults,
  SAMPLE_RESUME_CONTENT,
  type DocumentRecord,
} from "@/components/resumes/templates";

const nav = vi.hoisted(() => ({ params: new URLSearchParams(), push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({
  useRouter: () => nav,
  useParams: () => ({ id: "r" }),
  usePathname: () => "/resumes/r",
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
const failure = (message: string, status = 503) =>
  new Response(JSON.stringify({ message }), { status });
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
  it.each(["j", ""])("失效岗位不会阻塞其他选项，改选或移除后再创建 %s", async (replacement) => {
    nav.params.set("job_id", "gone");
    mockApi((path) => (path === "/jobs/gone" ? failure("岗位已删除", 404) : undefined));
    render(<Create />);
    change("标题", "保留的标题");
    const create = screen.getByRole("button", { name: "创建空白简历" });
    expect(create).toBeDisabled();
    expect(await screen.findByRole("alert")).toHaveTextContent("岗位已删除");
    expect(screen.getByRole("option", { name: "澄海 · 研发" })).toBeEnabled();
    fireEvent.submit(create.closest("form")!);
    expect(writes).toHaveLength(0);
    change("目标岗位", replacement);
    expect(screen.queryByRole("alert")).toBeNull();
    fireEvent.click(create);
    await waitFor(() => expect(writes).toHaveLength(1));
    expect(writes[0].body).toMatchObject({
      title: "保留的标题",
      target_job_id: replacement || null,
    });
  });
  it("单独重试指定岗位，保留已加载的分页选项并去重", async () => {
    nav.params.set("job_id", "other");
    const extra = { ...job, id: "other", company: "北辰" };
    let reads = 0;
    mockApi((path) => {
      if (path === "/jobs/other") return ++reads === 1 ? failure("岗位读取失败") : reply(extra);
      if (path === "/jobs?page_size=100&page=1") return reply({ items: [job], total: 101 });
      if (path === "/jobs?page_size=100&page=2") return reply({ items: [extra], total: 101 });
    });
    render(<Create />);
    await screen.findByText(/岗位读取失败/);
    expect(screen.getByRole("button", { name: "加载更多岗位" })).toBeEnabled();
    click("重试");
    await screen.findByText("北辰 · 研发");
    click("加载更多岗位");
    await waitFor(() => expect(screen.queryByText("加载更多岗位")).toBeNull());
    expect(fetch).toHaveBeenCalledTimes(4);
    expect(screen.getAllByText("北辰 · 研发")).toHaveLength(1);
    click("创建空白简历");
    expect(writes[0].body).toMatchObject({ target_job_id: "other" });
  });
  it("创建时岗位被删除，保留输入并阻止原编号再次提交", async () => {
    nav.params.set("job_id", "j");
    mockApi((path) => path === "/resumes" && writes.length === 1
      ? failure("关联岗位不存在", 404) : undefined);
    render(<Create />);
    await screen.findByText("澄海 · 研发");
    const create = screen.getByRole("button", { name: "创建空白简历" });
    await waitFor(() => expect(create).toBeEnabled());
    fireEvent.click(create);
    expect(await screen.findByRole("alert")).toHaveTextContent("关联岗位不存在");
    expect(screen.getByRole("button", { name: "创建空白简历" })).toBeDisabled();
    change("目标岗位", "");
    click("创建空白简历");
    expect(writes[1].body).toMatchObject({ target_job_id: null });
  });
  it("列表失败只重读列表，不重复读取已加载的岗位", async () => {
    nav.params.set("job_id", "j");
    let reads = 0;
    mockApi((path) => path === "/resumes" && ++reads === 1 ? failure("简历读取失败") : undefined);
    render(<Documents />);
    await screen.findByText("澄海 · 研发");
    await screen.findByText(/简历读取失败/);
    click("重试");
    await screen.findByText("校招简历");
    expect(fetch).toHaveBeenCalledTimes(3);
    expect(writes).toHaveLength(0);
  });
  it.each(["导入", "复制 校招简历", "创建定制副本"])("%s 失败后只允许刷新列表核对结果", async (action) => {
    if (action === "创建定制副本") nav.params.set("job_id", "j");
    mockApi((path) => path.startsWith("/resumes/") ? failure("请求中断") : undefined);
    render(<Documents />);
    await screen.findByText("校招简历");
    if (action === "导入") {
      fireEvent.change(screen.getByLabelText("选择简历文件"), {
        target: { files: [new File(["简历"], "resume.txt")] },
      });
    } else click(action);
    expect(await screen.findByRole("alert")).toHaveTextContent("请求中断");
    expect(screen.queryByRole("button", { name: "重试" })).toBeNull();
    click("刷新简历列表");
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
    expect(writes).toHaveLength(1);
    expect(fetch).toHaveBeenLastCalledWith("/api/v1/resumes", expect.anything());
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
    expect((writes[1].body as FormData).has("target_job_id")).toBe(false);
  });
  it("从岗位定制页导入时，核对目标岗位后随文件一起提交", async () => {
    nav.params.set("job_id", job.id);
    mockApi((path) => (path === "/resumes/import" ? reply({ id: "tailored" }) : undefined));
    render(<Documents />);
    expect(screen.getByRole("button", { name: "导入新简历" })).toBeDisabled();
    await screen.findByText("澄海 · 研发");
    expect(screen.getByRole("button", { name: "导入新简历" })).toBeEnabled();
    const file = new File(["简历"], "resume.txt");
    fireEvent.change(screen.getByLabelText("选择简历文件"), { target: { files: [file] } });
    await waitFor(() => expect(nav.push).toHaveBeenCalledWith("/resumes/tailored"));
    const form = writes[0].body as FormData;
    expect(form.get("file")).toBe(file);
    expect(form.get("target_job_id")).toBe(job.id);
  });
  it("目标岗位已失效时禁止导入并允许退出定制", async () => {
    nav.params.set("job_id", job.id);
    mockApi((path) =>
      path === "/jobs/j"
        ? new Response(JSON.stringify({ message: "岗位不存在" }), { status: 404 })
        : undefined,
    );
    render(<Documents />);
    expect(await screen.findByRole("alert")).toHaveTextContent("岗位不存在");
    expect(screen.getByRole("button", { name: "导入新简历" })).toBeDisabled();
    expect(screen.getByText("退出定制")).toHaveAttribute("href", "/resumes");
    expect(writes).toHaveLength(0);
  });
  it.each(["重试", "将校招简历设为主简历"])("切主简历失败保留原标记，点击%s只重发切换请求", async (retry) => {
    const primary = { ...record, id: "old", title: "原稿", is_primary: true };
    let failed = false;
    mockApi((path) => {
      if (path === "/resumes") return reply([primary, record]);
      if (path === "/resumes/r/primary") {
        if (failed) return reply({ ...record, is_primary: true });
        failed = true;
        return new Response(JSON.stringify({ message: "切换失败" }), { status: 503 });
      }
    });
    render(<Documents />);
    await screen.findByText("原稿");
    click("将校招简历设为主简历");
    expect(await screen.findByRole("alert")).toHaveTextContent("切换失败");
    expect(screen.getByText("主简历").closest("article")).toHaveTextContent("原稿");
    click(retry);
    await screen.findByRole("button", { name: "将原稿设为主简历" });
    expect(screen.getByText("主简历").closest("article")).toHaveTextContent("校招简历");
    expect(fetch).toHaveBeenCalledWith(
      "/api/v1/resumes/r/primary",
      expect.objectContaining({ method: "PUT" }),
    );
    expect(writes[1].body).toBeUndefined();
    expect(fetch).toHaveBeenCalledTimes(3);
    expect(writes.map((item) => item.path)).toEqual(["/resumes/r/primary", "/resumes/r/primary"]);
  });
  it("删除主简历后按服务端选出的新主简历更新标记", async () => {
    let removed = false;
    mockApi((path) => {
      if (path === "/resumes")
        return reply(
          removed
            ? [{ ...record, is_primary: true }]
            : [{ ...record, id: "old", title: "原稿", is_primary: true }, record],
        );
      if (path === "/resumes/old") {
        removed = true;
        return new Response(null, { status: 204 });
      }
    });
    render(<Documents />);
    await screen.findByText("原稿");
    click("删除 原稿");
    click("确认删除");
    await waitFor(() =>
      expect(screen.getByText("主简历").closest("article")).toHaveTextContent("校招简历"),
    );
    expect(screen.queryByText("原稿")).toBeNull();
  });
});

async function openEditor() {
  render(<Editor />);
  await screen.findByLabelText("简历标题");
  await screen.findByText("澄海 · 研发");
}

describe("离开简历编辑页", () => {
  beforeEach(() => {
    history.replaceState({ page: "editor" }, "", "/resumes/r");
    saveAuthSession({
      user: { id: "u", email: "test@example.com", name: "林" },
      access_token: "access",
      refresh_token: "refresh",
    });
  });
  afterEach(() => {
    clearAuthSession();
    history.replaceState(null, "", "/");
  });

  async function editNow() {
    render(<AppShell><Editor /></AppShell>);
    await screen.findByText("澄海 · 研发");
    change("简历标题", "刚输入的标题");
  }

  function jump(method: string) {
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    change("搜索页面与功能", "总览罗盘");
    if (method === "回车") fireEvent.keyDown(screen.getByRole("searchbox"), { key: "Enter" });
    else click("总览罗盘");
  }

  it.each(["回车", "点击"])("刚输入后通过 Ctrl+K %s跳转，只有确认一次才离开", async (method) => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await editNow();
    jump(method);
    expect(confirm).toHaveBeenCalledOnce();
    expect(nav.push).not.toHaveBeenCalled();
    expect(screen.getByLabelText("简历标题")).toHaveValue("刚输入的标题");
    confirm.mockReturnValue(true);
    jump(method);
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(nav.push).toHaveBeenCalledExactlyOnceWith("/dashboard");
  });

  it("保存失败后离开仍需确认，重试保存后可直接跳转", async () => {
    mockApi((path, body) => path === "/resumes/r" && body && writes.length === 1
      ? new Response(JSON.stringify({ message: "保存失败" }), { status: 503 })
      : undefined);
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await editNow();
    click("保存");
    await screen.findByText("保存失败");
    expect(fireEvent.click(screen.getByRole("link", { name: "总览罗盘" }))).toBe(false);
    expect(fireEvent.click(screen.getByLabelText("我的简历"))).toBe(false);
    expect(window.dispatchEvent(new Event("beforeunload", { cancelable: true }))).toBe(false);
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(screen.getByLabelText("简历标题")).toHaveValue("刚输入的标题");
    click("重试");
    await screen.findByText(/已保存 · v6/);
    expect(writes[1].body).toEqual({ title: "刚输入的标题", expected_version: 5 });
    expect(window.dispatchEvent(new Event("beforeunload", { cancelable: true }))).toBe(true);
    jump("回车");
    expect(nav.push).toHaveBeenCalledWith("/dashboard");
    expect(confirm).toHaveBeenCalledTimes(2);
  });

  it("页内跳转、下载和新标签页不打断编辑，取消退出不提交注销请求", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await editNow();
    const follow = vi.fn((e: React.MouseEvent) => e.preventDefault());
    render(<>
      <a href="#content" onClick={follow}>正文</a>
      <a href="/file" download onClick={follow}>下载</a>
      <a href="/other" target="_blank" onClick={follow}>另开</a>
      <a href="/other" onClick={follow}>新标签</a>
    </>);
    for (const label of ["正文", "下载", "另开"]) fireEvent.click(screen.getByText(label));
    fireEvent.click(screen.getByText("新标签"), { ctrlKey: true });
    expect(follow).toHaveBeenCalledTimes(4);
    expect(confirm).not.toHaveBeenCalled();
    click("打开账号与个人设置菜单");
    fireEvent.click(screen.getByRole("menuitem", { name: "退出登录" }));
    expect(confirm).toHaveBeenCalledOnce();
    expect(writes).toHaveLength(0);
    expect(screen.getByLabelText("简历标题")).toHaveValue("刚输入的标题");
  });

  it.each([-2, 1])("取消跨 %i 条历史记录的跳转时回到原条目，不重复确认", async (offset) => {
    const entry = { index: 3 };
    vi.stubGlobal("navigation", { currentEntry: entry });
    const go = vi.spyOn(history, "go").mockImplementation(() => {});
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    await editNow();
    history.replaceState({}, "", "/resumes");
    entry.index += offset;
    window.dispatchEvent(new PopStateEvent("popstate"));
    expect(go).toHaveBeenCalledExactlyOnceWith(-offset);
    entry.index = 3;
    history.replaceState({}, "", "/resumes/r");
    window.dispatchEvent(new PopStateEvent("popstate"));
    expect(confirm).toHaveBeenCalledOnce();
  });

  it("取消浏览器返回时保留编辑器及路由状态，确认后交给路由处理", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValue(false);
    const onRoute = vi.fn();
    await editNow();
    window.addEventListener("popstate", onRoute);
    try {
      history.replaceState({ page: "list" }, "", "/resumes");
      window.dispatchEvent(new PopStateEvent("popstate"));
      expect(confirm).toHaveBeenCalledOnce();
      expect(onRoute).not.toHaveBeenCalled();
      expect(location.pathname).toBe("/resumes/r");
      expect(history.state).toEqual({ page: "editor" });
      expect(screen.getByLabelText("简历标题")).toHaveValue("刚输入的标题");
      confirm.mockReturnValue(true);
      history.replaceState({ page: "list" }, "", "/resumes");
      window.dispatchEvent(new PopStateEvent("popstate"));
      expect(onRoute).toHaveBeenCalledOnce();
    } finally {
      window.removeEventListener("popstate", onRoute);
    }
  });
});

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


describe("岗位对照", () => {
  const raw = "招聘后端工程师，要求熟悉 Go 和 Redis，具备故障处理经验，有平台开发经历优先。";
  const content = SAMPLE_RESUME_CONTENT;
  const clarification = {
    jd_requirement: "具备故障处理经验",
    reason: "补充自己在故障处理中的职责",
    current_resume_text: content.projects[0].bullets[0].text,
    evidence_quote: "故障接管机制",
    section_path: "/projects/0/bullets/0/text",
    section_label: "云原生任务调度平台 · 第 1 条",
    suggested_rewrite: null,
    suggestion_id: null,
  };
  const analysis = {
    summary_note: "对照本次岗位要求",
    matched: [{
      jd_requirement: "熟悉 Go",
      resume_evidence: content.skills[0].items,
      section_path: "/skills/0/items",
      section_label: "工程能力 · 技能清单",
    }],
    needs_clarification: [clarification],
    unresolved: [{ jd_requirement: "平台开发经历", reason: "找不到足够的原文依据" }],
    real_gaps: [{ jd_requirement: "轮值支持", advice: "了解轮值流程", topic_key: null }],
  };

  async function analyze(result: unknown = analysis) {
    mockApi((path) => {
      if (path.endsWith("/jd-match")) return reply(result);
      if (path.endsWith("/pitch")) return reply({ elevator_pitch_30s: "本轮文稿", key_highlights: [] });
    });
    await openEditor();
    click("岗位对照");
    change("粘贴职位描述（至少 30 字）", raw);
    click("分析匹配度");
    await screen.findByText(analysis.summary_note);
  }

  it("待核对与需补足分别呈现，未映射知识点和无改写的条目不创建操作", async () => {
    await analyze();
    expect(screen.getByRole("heading", { name: "待核对 · 1" })).toBeVisible();
    expect(screen.getByText("找不到足够的原文依据")).toBeVisible();
    expect(screen.getByRole("heading", { name: "需要补足 · 1" })).toBeVisible();
    expect(screen.getByText("了解轮值流程")).toBeVisible();
    expect(screen.queryByRole("button", { name: "加入准备清单" })).toBeNull();
    expect(screen.queryByRole("button", { name: "查看改写建议" })).toBeNull();
    expect(screen.getByRole("button", { name: "诊断" })).toBeVisible();
    click(/工程能力 · 技能清单/);
    await waitFor(() => expect(screen.getByDisplayValue(content.skills[0].items)).toHaveFocus());
    click("岗位对照");
    click(/云原生任务调度平台 · 第 1 条/);
    await waitFor(() => expect(screen.getByDisplayValue(clarification.current_resume_text)).toHaveFocus());
    expect(writes).toHaveLength(1);
  });

  it("仅将既有标识又有改写内容的建议送入诊断", async () => {
    await analyze({
      ...analysis,
      needs_clarification: [
        clarification,
        { ...clarification, suggestion_id: "skip" },
        { ...clarification, suggestion_id: "review", suggested_rewrite: "实现租约续期与故障接管" },
      ],
    });
    click("查看改写建议");
    expect(screen.getByLabelText("建议改写")).toHaveValue("实现租约续期与故障接管");
    expect(screen.getByText(/待处理 1 条/)).toBeVisible();
  });

  it("能够分别定位教育、实习和获奖证据，不根据标签推测字段", async () => {
    const cases = [
      ["/education/0/degree", content.education[0].degree],
      ["/education/0/highlights/0", content.education[0].highlights[0]],
      ["/internships/0/bullets/1/text", content.internships[0].bullets[1].text],
      ["/awards/0/title", content.awards[0].title],
      ["/awards/0/detail", content.awards[0].detail],
    ];
    await analyze({
      ...analysis,
      matched: cases.map(([path, text], index) => ({
        jd_requirement: "条件 " + index,
        section_path: path,
        section_label: "对应经历 " + index,
        resume_evidence: text,
      })),
    });
    for (const [index, [, text]] of cases.entries()) {
      click("定位原文 对应经历 " + index);
      await waitFor(() => expect(screen.getByDisplayValue(text)).toHaveFocus());
      click("岗位对照");
    }
    expect(writes).toHaveLength(1);
  });

  it("从匹配结果创建副本时沿用已验证的分析", async () => {
    const verified = { ...analysis, copy_proof: "verified" };
    mockApi((path) => {
      if (path.endsWith("/jd-match")) return reply(verified);
      if (path.endsWith("/create-tailored-copy")) return reply({ resume: { id: "copy" } });
    });
    await openEditor();
    click("岗位对照");
    const picker = screen.getByLabelText("对照岗位");
    await within(picker).findByRole("option", { name: "澄海 · 研发" });
    change("对照岗位", "j");
    click("分析匹配度");
    await screen.findByText(analysis.summary_note);
    click("创建定制副本");
    await waitFor(() =>
      expect(writes).toContainEqual({
        path: "/resumes/r/create-tailored-copy",
        body: { job_id: "j", previous_match: verified },
      }),
    );
  });

  it("切换岗位或修改粘贴内容后清除上次对照结果", async () => {
    await analyze();
    change("粘贴职位描述（至少 30 字）", raw + "熟悉 Kafka。");
    expect(screen.queryByText(analysis.summary_note)).toBeNull();
    click("分析匹配度");
    await screen.findByText(analysis.summary_note);
    change("对照岗位", "j");
    expect(screen.queryByText(analysis.summary_note)).toBeNull();
  });

  it("更新正文后不再显示过期依据和文稿，保留岗位文本供重新分析", async () => {
    await analyze();
    click("生成文稿");
    await screen.findByText("本轮文稿");
    click("内容");
    change("求职方向", "存储研发");
    click("岗位对照");
    expect(screen.queryByText(analysis.summary_note)).toBeNull();
    expect(screen.queryByText("本轮文稿")).toBeNull();
    expect(screen.getByLabelText("粘贴职位描述（至少 30 字）")).toHaveValue(raw);
    click("分析匹配度");
    await screen.findByText(analysis.summary_note);
    expect(screen.queryByText("本轮文稿")).toBeNull();
  });
});

describe("简历内容核实", () => {
  it.each(["[请核实补充：具体指标]", "【待核实】", "（请补充实测耗时变化，如从 Xms 降至 Yms）"])(
    "含 %s 的建议无法一键采纳，可改成有依据的文字后提交",
    async (marker) => {
      const suggestion = {
        id: "metric",
        section_path: "/projects/0/bullets/0/text",
        original_text: SAMPLE_RESUME_CONTENT.projects[0].bullets[0].text,
        suggested_text: "实现故障恢复" + marker,
        reason: "说明恢复时间",
        suggestion_type: "rewrite",
      };
      mockApi((path) => {
        if (path === "/resumes/r") return reply({ ...record, pending_suggestions: [suggestion] });
        if (path.endsWith("/decide")) return reply({ resume: { ...record, version: 6 } });
      });
      await openEditor();
      click(/^诊断/);
      expect(screen.getByRole("button", { name: "采纳" })).toBeDisabled();
      expect(screen.getByText(/请先移除编辑提示/)).toBeVisible();
      change("建议改写", "实现故障恢复（待补充）");
      expect(screen.getByRole("button", { name: "采纳修改稿" })).toBeDisabled();
      change("建议改写", "实现故障接管，并验证恢复流程。");
      click("采纳修改稿");
      await screen.findByText(/已保存 · v6/);
      expect(writes).toEqual([{
        path: "/resumes/r/suggestions/metric/decide",
        body: { action: "accept", edited_text: "实现故障接管，并验证恢复流程。" },
      }]);
    },
  );

  it("未核实的指标可定位原文，保持当前简历不变", async () => {
    const suggestion = {
      id: "metric",
      section_path: "/projects/1/bullets/0/text",
      original_text: record.content_json.projects[1].bullets[0].text,
      suggested_text: "覆盖 70 个院系",
      reason: "补充覆盖范围",
      suggestion_type: "metric_missing",
    };
    mockApi((path) => path === "/resumes/r" ? reply({ ...record, pending_suggestions: [suggestion] }) : undefined);
    await openEditor();
    click(/^诊断/);
    expect(screen.getByRole("button", { name: "采纳" })).toBeDisabled();
    click("去正文修改");
    await waitFor(() => expect(screen.getByDisplayValue(suggestion.original_text)).toHaveFocus());
    expect(writes).toHaveLength(0);
  });

  it("服务端退回没有依据的数字时保留编辑稿，核实后可以重新采纳", async () => {
    const suggestion = {
      id: "check",
      section_path: "/projects/0/bullets/0/text",
      original_text: record.content_json.projects[0].bullets[0].text,
      suggested_text: "实现故障接管",
      reason: "说明恢复效果",
      suggestion_type: "rewrite",
    };
    const message = "改写中有原句和引用未支持的数字。";
    mockApi((path) => {
      if (path === "/resumes/r") return reply({ ...record, pending_suggestions: [suggestion] });
      if (path.endsWith("/decide")) {
        if (writes.length === 1) {
          return new Response(JSON.stringify({ code: 42201, message }), { status: 422 });
        }
        return reply({ resume: { ...record, version: 6 } });
      }
    });
    await openEditor();
    click(/^诊断/);
    change("建议改写", "将恢复时间缩短至 4 秒");
    click("采纳修改稿");
    await screen.findByText(message);
    expect(screen.getByLabelText("建议改写")).toHaveValue("将恢复时间缩短至 4 秒");
    expect(screen.getByRole("button", { name: "采纳修改稿" })).toBeDisabled();
    click("去正文修改");
    await waitFor(() => expect(screen.getByDisplayValue(suggestion.original_text)).toHaveFocus());
    click(/^诊断/);
    change("建议改写", "实现故障接管并验证恢复流程");
    click("采纳修改稿");
    await screen.findByText(/已保存 · v6/);
    expect(writes[1].body).toEqual({ action: "accept", edited_text: "实现故障接管并验证恢复流程" });
  });

  it("旧版字符串成果和折叠的基本信息都能定位到正文", async () => {
    const content = structuredClone(SAMPLE_RESUME_CONTENT);
    content.basics.headline = "[待核实]";
    const text = "原有项目 [待补充]";
    Reflect.set(content.projects[0].bullets, 0, text);
    const issues = [
      { path: "basics.headline", label: "求职意向", message: "核实意向" },
      { path: "projects.0.bullets.0", label: "旧版成果", message: "核实成果" },
    ];
    mockApi((path, body) => {
      if (path === "/resumes/r" && !body) return reply({ ...record, content_json: content });
      if (path.endsWith("/export-pdf")) {
        return new Response(JSON.stringify({ data: { issues } }), { status: 422 });
      }
    });
    await openEditor();
    fireEvent.click(screen.getByText("基本信息"));
    click("导出 PDF");
    await screen.findByText("核实意向");
    click("定位修改 求职意向");
    expect(screen.getByLabelText("求职方向")).toHaveFocus();
    expect(screen.getByLabelText("求职方向")).toBeVisible();
    click("定位修改 旧版成果");
    const field = await screen.findByDisplayValue(text);
    expect(field).toHaveFocus();
    fireEvent.change(field, { target: { value: "已补充项目内容" } });
    expect(screen.queryByText("核实成果")).toBeNull();
    expect(writes).toHaveLength(1);
  });

  it("导出受阻时可逐项定位，在内容中修改后导出新版本", async () => {
    const content = structuredClone(SAMPLE_RESUME_CONTENT);
    content.projects[1].bullets[0].text = "维护服务[请核实补充：具体指标]";
    content.education[0].highlights = ["已保留的内容", "[待补充]"];
    const link = vi.spyOn(HTMLAnchorElement.prototype, "click").mockClear().mockImplementation(() => {});
    vi.stubGlobal("URL", class extends URL {
      static createObjectURL() { return "blob:checked"; }
      static revokeObjectURL() {}
    });
    const issues = [
      { path: "projects.1.bullets.0.text", label: "项目经历 · 第 2 项 · 第 1 条描述", message: "请核实具体指标" },
      { path: "education.0.highlights.1", label: "教育背景 · 第 1 项 · 亮点 2", message: "请补充亮点" },
    ];
    mockApi((path, body) => {
      if (path === "/resumes/r" && !body) return reply({ ...record, content_json: content });
      if (path.endsWith("/export-pdf")) {
        if (writes.length === 1)
          return new Response(JSON.stringify({ message: "有待核实的编辑提示", data: { issues } }), { status: 422 });
        return new Response("%PDF-");
      }
    });
    await openEditor();
    click("排版");
    click("导出 PDF");
    await screen.findByText("请核实具体指标");
    expect(link).not.toHaveBeenCalled();
    click(/项目经历 · 第 2 项/);
    const bullet = await screen.findByDisplayValue(content.projects[1].bullets[0].text);
    expect(bullet).toHaveFocus();
    fireEvent.change(bullet, { target: { value: "维护服务 [Go]（待核实）" } });
    expect(screen.getByText("请核实具体指标")).toBeVisible();
    fireEvent.change(bullet, { target: { value: "维护服务 [Go]" } });
    expect(screen.queryByText("请核实具体指标")).toBeNull();
    click(/教育背景 · 第 1 项/);
    const highlights = await screen.findByLabelText(/教育亮点/);
    expect(highlights).toHaveFocus();
    expect(highlights).toHaveProperty("selectionStart", "已保留的内容\n".length);
    expect(highlights).toHaveProperty("selectionEnd", "已保留的内容\n[待补充]".length);
    fireEvent.change(highlights, { target: { value: "已保留的内容" } });
    click("导出 PDF");
    await waitFor(() => expect(link).toHaveBeenCalledOnce());
    expect(writes.map((w) => w.path)).toEqual(["/resumes/r/export-pdf", "/resumes/r", "/resumes/r/export-pdf"]);
    expect(writes[0].body).toEqual({ expected_version: 5 });
    expect(writes[2].body).toEqual({ expected_version: 6 });
    expect(screen.queryByText("有待核实的编辑提示")).toBeNull();
    link.mockRestore();
  });

  it("导出时检测到版本冲突，提示加载新版本并保留页面内容", async () => {
    mockApi((path) => path.endsWith("/export-pdf")
      ? new Response(JSON.stringify({ code: 40902, message: "简历版本已更新" }), { status: 409 })
      : undefined);
    await openEditor();
    click("导出 PDF");
    await screen.findByText("简历版本已更新");
    expect(screen.getByRole("button", { name: "重新加载最新版本" })).toBeEnabled();
    expect(screen.getByRole("button", { name: "导出 PDF" })).toBeDisabled();
  });
});
