// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ChatPage from "../components/chat/ChatPage";
import LibraryPage from "../components/library/LibraryPage";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, streamApiEventsMock, pushMock, routerMock } = vi.hoisted(() => {
  const apiRequestMock = vi.fn();
  const streamApiEventsMock = vi.fn();
  const pushMock = vi.fn();
  return {
    apiRequestMock,
    streamApiEventsMock,
    pushMock,
    routerMock: { push: pushMock, replace: vi.fn() },
  };
});

vi.mock("next/navigation", () => ({
  useRouter: () => routerMock,
  useSearchParams: () => new URLSearchParams("?doc_id=doc-1"),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});
vi.mock("@/lib/sse", () => ({ streamApiEvents: streamApiEventsMock }));

const document = {
  id: "doc-1",
  folder: "notes",
  title: "Redis AOF 面经.md",
  file_type: "md",
  file_size_bytes: 4096,
  parse_status: "indexed",
  chunk_count: 3,
  created_at: "2026-12-08T08:00:00Z",
  updated_at: "2026-12-08T08:00:00Z",
};

afterEach(cleanup);
beforeEach(() => {
  sessionStorage.clear();
  apiRequestMock.mockReset();
  streamApiEventsMock.mockReset();
  pushMock.mockReset();
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
});

describe("资料库页面", () => {
  it("previews an indexed document and opens chat with that source selected", async () => {
    apiRequestMock.mockImplementation(async (path: string) => {
      if (path.startsWith("/library/documents?")) {
        return { items: [document], total: 1, page: 1, page_size: 100 };
      }
      if (path === "/library/documents/doc-1/preview") {
        return {
          document,
          content: "Redis AOF fsync policy can be always, everysec, or no.",
          chunks: 3,
        };
      }
      return {};
    });
    render(<LibraryPage />);

    expect(await screen.findByText("Redis AOF 面经.md")).toBeInTheDocument();
    expect(screen.getByText("已索引 · 3 片段")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "预览内容" }));
    const preview = await screen.findByRole("dialog", { name: "资料内容预览" });
    expect(within(preview).getByText(/Redis AOF fsync policy/)).toBeInTheDocument();
    fireEvent.click(within(preview).getByRole("button", { name: "引用到 AI 搭档" }));
    expect(pushMock).toHaveBeenCalledWith("/chat?doc_id=doc-1");
  });
});

describe("AI 搭档页面", () => {
  it("selects a linked source, sends a streaming question, and renders citations", async () => {
    apiRequestMock.mockImplementation(async (path: string, options?: RequestInit) => {
      if (path === "/chat/threads" && options?.method === "POST") {
        return {
          thread: { id: "thread-1", title: "新对话", context_application_id: null },
          suggestions: ["先复习 Redis AOF fsync 策略"],
        };
      }
      if (path === "/chat/threads") return [];
      if (path.startsWith("/library/documents?")) {
        return { items: [document], total: 1, page: 1, page_size: 100 };
      }
      if (path === "/chat/threads/thread-1/messages") return { items: [] };
      return {};
    });
    streamApiEventsMock.mockImplementation(async (_path: string, options: {
      onEvent: (event: { event: string; data: unknown }) => void;
    }) => {
      options.onEvent({ event: "delta", data: { content: "Redis AOF should match the durability target." } });
      options.onEvent({
        event: "citation",
        data: {
          index: 1,
          document_id: "doc-1",
          title: document.title,
          heading_path: "Redis > AOF",
          quote: "everysec balances durability and latency",
        },
      });
      options.onEvent({ event: "done", data: { message_id: "message-1" } });
    });

    render(<ChatPage />);
    expect(await screen.findByText("先复习 Redis AOF fsync 策略")).toBeInTheDocument();
    expect(within(screen.getByLabelText("已引用资料")).getByText(document.title)).toBeInTheDocument();
    fireEvent.change(screen.getByRole("textbox", { name: "发送给 AI 搭档" }), {
      target: { value: "Redis AOF 的 fsync 如何选择？" },
    });
    fireEvent.click(screen.getByRole("button", { name: "发送消息" }));

    expect(await screen.findByText(/durability target/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Redis AOF 面经\.mdRedis > AOF/ }));
    expect(screen.getByText(/everysec balances durability and latency/)).toBeInTheDocument();
    await waitFor(() => expect(streamApiEventsMock).toHaveBeenCalledWith(
      "/chat/threads/thread-1/messages",
      expect.objectContaining({
        body: expect.objectContaining({
          content: "Redis AOF 的 fsync 如何选择？",
          referenced_doc_ids: ["doc-1"],
        }),
      }),
    ));
  });
});
