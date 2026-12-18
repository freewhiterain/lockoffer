// @vitest-environment jsdom
import React from "react";
import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import LibraryPage from "@/app/(workspace)/library/page";
import { formatFileType } from "@/components/library/catalog";

it("已上传文件和示例资料使用一致的文件类型", () => {
  expect(formatFileType("text/markdown; charset=UTF-8")).toBe(
    formatFileType("md"),
  );
  expect(
    formatFileType(
      "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ),
  ).toBe("DOCX");
  expect(formatFileType("pdf")).toBe("PDF");
});

const nav = vi.hoisted(() => ({
  params: new URLSearchParams(),
  replace: vi.fn(),
}));
vi.mock("next/navigation", () => ({
  useSearchParams: () => nav.params,
  useRouter: () => nav,
}));
const ok = (data: unknown) =>
  new Response(JSON.stringify({ code: 0, data }), {
    status: 200,
    headers: { "Content-Type": "application/json" },
  });
const documentItem = {
  id: "doc1",
  visibility: "private",
  folder: "project",
  title: "分布式系统笔记",
  file_type: "md",
  file_size_bytes: 1024,
  parse_status: "completed",
  chunk_count: 3,
  created_at: "2026-01-01",
  updated_at: "2026-01-01",
};
const page = { items: [documentItem], total: 1, page: 1, page_size: 12 };
const preview = {
  document: documentItem,
  content: "# 预览标题\n\n正文内容",
  chunks: 3,
};
const click = (name: string | RegExp) =>
  fireEvent.click(screen.getByRole("button", { name }));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  nav.params = new URLSearchParams();
});

describe("资料库", () => {
  it("切换资料来源后，用 Markdown 在对话框预览全文", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname.endsWith("/preview")) return ok(preview);
      return ok(
        url.searchParams.get("scope") === "system"
          ? { ...page, items: [], total: 0 }
          : page,
      );
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<LibraryPage />);
    await user.click(await screen.findByRole("button", { name: "系统知识库" }));
    await waitFor(() =>
      expect(
        fetchMock.mock.calls.some(([url]) =>
          String(url).includes("scope=system"),
        ),
      ).toBe(true),
    );
    await user.click(screen.getByRole("button", { name: "我的资料" }));
    await user.click(
      await screen.findByRole("button", { name: "预览 分布式系统笔记" }),
    );
    const dialog = await screen.findByRole("dialog");
    expect(
      await within(dialog).findByRole("heading", { name: "预览标题" }),
    ).toBeInTheDocument();
    expect(within(dialog).getByText("正文内容")).toBeInTheDocument();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("保留检索条件翻页，按字符高亮，并打开只读片段和全文", async () => {
    const calls: URL[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: string) => {
        const url = new URL(input, "http://localhost");
        calls.push(url);
        if (url.pathname.endsWith("/chunks/part"))
          return ok({ chunk_index: 1, content: "片段原文" });
        if (url.pathname.endsWith("/preview")) return ok(preview);
        return ok({
          ...page,
          page: Number(url.searchParams.get("page")),
          total: 13,
          items: [
            {
              ...documentItem,
              visibility: "system",
              match: url.searchParams.has("q")
                ? {
                    field: "content",
                    excerpt: "📚索引",
                    start: 1,
                    end: 3,
                    chunk_id: "part",
                    chunk_index: 1,
                  }
                : null,
            },
          ],
        });
      }),
    );
    render(<LibraryPage />);
    click("系统知识库");
    click("项目文档");
    fireEvent.change(screen.getByLabelText("解析状态"), {
      target: { value: "indexed" },
    });
    fireEvent.change(screen.getByRole("searchbox"), {
      target: { value: "索引" },
    });
    click("搜索");
    await screen.findByText("第 1 / 2 页");
    click("下一页");
    await screen.findByText("第 2 / 2 页");
    expect(Object.fromEntries(calls.at(-1)!.searchParams)).toMatchObject({
      folder: "project",
      scope: "system",
      q: "索引",
      page: "2",
      parse_status: "indexed",
    });
    expect(screen.getByText("索引").tagName).toBe("MARK");
    expect(screen.queryByRole("button", { name: /删除/ })).toBeNull();
    click(/正文 · 片段 2/);
    await screen.findByText("片段原文");
    click("全文预览");
    await screen.findByText("正文内容");
  });

  it("上传到个人文件夹并刷新解析状态，确认后删除", async () => {
    let item: typeof documentItem | null = null;
    let upload: FormData | undefined;
    let deleted = "";
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          upload = init.body as FormData;
          item = { ...documentItem, parse_status: "pending" };
          return ok({ document: item, job_id: "job1" });
        }
        if (init?.method === "DELETE") {
          item = null;
          deleted = url;
          return ok({ deleted: true });
        }
        return ok({ ...page, items: item ? [item] : [], total: item ? 1 : 0 });
      }),
    );
    render(<LibraryPage />);
    click("上传资料");
    const file = new File(["内容"], "笔记.md");
    await userEvent.setup().upload(screen.getByLabelText("选择文件"), file);
    fireEvent.change(screen.getByLabelText("保存到我的资料"), {
      target: { value: "project" },
    });
    click("确认上传");
    await screen.findByText("已上传「分布式系统笔记」。解析状态会自动刷新。");
    expect(upload!.get("folder")).toBe("project");
    expect(upload!.get("file")).toBe(file);
    expect(
      await screen.findByText("解析中", { selector: "span" }),
    ).toBeInTheDocument();
    item = documentItem;
    click("刷新状态");
    await screen.findByText("已完成", { selector: "span" });
    click("删除 分布式系统笔记");
    expect(deleted).toBe("");
    click("确认删除");
    await screen.findByText("已删除「分布式系统笔记」。");
    expect(deleted).toMatch(/\/library\/documents\/doc1$/);
    expect(screen.queryByRole("button", { name: /删除 分布式/ })).toBeNull();
  });

  it("片段链接支持失败重试和关闭", async () => {
    nav.params = new URLSearchParams("document_id=doc1&chunk_id=part");
    let failed = false;
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string) => {
        if (!url.endsWith("/doc1/chunks/part")) return ok(page);
        if (failed) return ok({ chunk_index: 4, content: "引用段落" });
        failed = true;
        return new Response(JSON.stringify({ message: "服务繁忙" }), {
          status: 503,
        });
      }),
    );
    render(<LibraryPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("服务繁忙");
    click("重试");
    await screen.findByText("引用段落");
    click("关闭");
    expect(nav.replace).toHaveBeenCalledWith("/library", { scroll: false });
  });
});
