"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { apiRequest, apiStreamSse } from "@/lib/api";
import type { ChatThread } from "@/lib/types";

export type Citation = {
  index?: number;
  source_type?: string;
  source_id?: string;
  title?: string;
  document_id?: string;
  chunk_id?: string;
  heading_path?: string;
  quote?: string;
  source_available?: boolean;
  url?: string;
  topic_key?: string;
};
export type Message = {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations_json?: Citation[];
  referenced_doc_ids?: string[];
  interrupted?: boolean;
};
type History = { items: Message[]; next_before_id?: string | null };
type Payload = {
  content: string;
  model: "fast" | "strong";
  profile_id?: string;
  referenced_doc_ids: string[];
  auto_retrieve: boolean;
};
const root = "/chat/threads";
const endpoint = (thread: string) => root + "/" + thread + "/messages";
const explain = (error: unknown) =>
  error instanceof Error ? error.message : "暂时无法连接，请稍后重试。";

export function useResource<T>(path: string) {
  const [value, setValue] = useState<{ key: string; data?: T; error?: string }>();
  const [version, setVersion] = useState(0);
  const key = path + "#" + version;
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<T>(path, { signal: controller.signal }).then(
      (data) => {
        if (!controller.signal.aborted) setValue({ key, data });
      },
      (error) => {
        if (!controller.signal.aborted) setValue({ key, error: explain(error) });
      },
    );
    return () => controller.abort();
  }, [key, path]);
  return {
    data: value?.key === key ? value.data : undefined,
    error: value?.key === key ? value.error : undefined,
    retry: () => setVersion((n) => n + 1),
  };
}

export function useChat() {
  const [threads, setThreads] = useState<ChatThread[]>([]);
  const [current, setCurrent] = useState<ChatThread>();
  const [messages, setMessages] = useState<Message[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [historyError, setHistoryError] = useState("");
  const [busy, setBusy] = useState<"sending" | "creating" | "older" | null>(null);
  const [error, setError] = useState("");
  const history = useRef<AbortController | null>(null);
  const action = useRef<AbortController | null>(null);
  const serial = useRef(0);

  const open = useCallback(async (thread?: ChatThread) => {
    if (action.current) return;
    history.current?.abort();
    const controller = new AbortController();
    history.current = controller;
    const { signal } = controller;
    setLoading(true);
    setHistoryError("");
    setError("");
    setCursor(null);
    setMessages([]);
    setCurrent(thread);
    setSuggestions([]);
    try {
      if (!thread) {
        const list = await apiRequest<ChatThread[]>(root, { signal });
        if (signal.aborted) return;
        setThreads(list);
        thread = list[0];
        setCurrent(thread);
      }
      if (!thread) return;
      const page = await apiRequest<History>(endpoint(thread.id) + "?limit=30", { signal });
      if (signal.aborted) return;
      setMessages(page.items);
      setCursor(page.next_before_id ?? null);
    } catch (e) {
      if (!signal.aborted) setHistoryError(explain(e));
    } finally {
      if (!signal.aborted) setLoading(false);
    }
  }, []);
  useEffect(() => {
    void open();
    return () => {
      history.current?.abort();
      action.current?.abort();
      action.current = null;
    };
  }, [open]);

  async function perform(
    kind: NonNullable<typeof busy>,
    work: (signal: AbortSignal) => Promise<void>,
  ) {
    if (action.current || loading) return false;
    const controller = new AbortController();
    action.current = controller;
    setBusy(kind);
    setError("");
    try {
      await work(controller.signal);
      return !controller.signal.aborted;
    } catch (e) {
      if (action.current === controller)
        setError(controller.signal.aborted ? "已停止生成，问题已保留在输入框。" : explain(e));
      return false;
    } finally {
      if (action.current === controller) {
        action.current = null;
        setBusy(null);
      }
    }
  }
  function older() {
    if (!cursor || !current) return;
    return perform("older", async (signal) => {
      const query = new URLSearchParams({ limit: "30", before_id: cursor });
      const page = await apiRequest<History>(endpoint(current.id) + "?" + query, { signal });
      if (signal.aborted) return;
      setMessages((previous) => [...page.items, ...previous]);
      setCursor(page.next_before_id ?? null);
    });
  }
  async function create(signal: AbortSignal, title: string, application: string) {
    const result = await apiRequest<{ thread: ChatThread; suggestions: string[] }>(root, {
      method: "POST",
      body: JSON.stringify({
        title: title.trim() || null,
        context_application_id: application || null,
      }),
      signal,
    });
    signal.throwIfAborted();
    setCurrent(result.thread);
    setThreads((previous) => [result.thread, ...previous]);
    setSuggestions(result.suggestions ?? []);
    setMessages([]);
    setCursor(null);
    setHistoryError("");
    return result.thread;
  }
  function start(title: string, application: string) {
    return perform("creating", async (signal) => {
      await create(signal, title, application);
    });
  }
  function send(body: Payload) {
    return perform("sending", async (signal) => {
      const thread = current ?? (await create(signal, "", ""));
      const id = "local-" + ++serial.current;
      const prompt: Message = {
        id,
        role: "user",
        content: body.content,
        referenced_doc_ids: body.referenced_doc_ids,
      };
      const reply: Message = { id: id + "-answer", role: "assistant", content: "" };
      let text = "",
        done = false,
        received = false;
      const citations: Citation[] = [];
      setMessages((previous) => [...previous, prompt, reply]);
      try {
        await apiStreamSse(
          endpoint(thread.id),
          body,
          ({ event, data }) => {
            signal.throwIfAborted();
            if (done || !data || typeof data !== "object") return;
            const value = data as {
              content?: string;
              delta?: string;
              message_id?: string;
              message?: string;
            };
            if (event === "error") throw new Error(value.message || "回答中断，请稍后重试。");
            if (event === "delta") text += value.content ?? value.delta ?? "";
            else if (event === "citation") {
              // Publish the sources together with the final answer, never a partial stream.
              citations.push(data as Citation);
              return;
            } else if (event === "done") {
              text = value.content ?? text;
              done = true;
            } else return;
            received = true;
            const next = {
              ...reply,
              content: text,
              citations_json: done ? citations : undefined,
              id: done && text.trim() && value.message_id ? value.message_id : reply.id,
            };
            setMessages((previous) => previous.map((row) => (row.id === reply.id ? next : row)));
          },
          { signal },
        );
        signal.throwIfAborted();
        if (!done || !text.trim())
          throw new Error("连接中断，未收到完整回答。请先同步记录再决定是否重发。");
        const updated = {
          ...thread,
          title: thread.title === "新对话" ? body.content.slice(0, 72) : thread.title,
          updated_at: new Date().toISOString(),
        };
        setCurrent(updated);
        setThreads((previous) => [updated, ...previous.filter((item) => item.id !== thread.id)]);
      } catch (e) {
        // The backend may already have committed the prompt. Never resend implicitly.
        setMessages((previous) =>
          received && text.trim()
            ? previous.map((row) => (row.id === reply.id ? { ...row, interrupted: true } : row))
            : previous.filter((row) => row.id !== id && row.id !== reply.id),
        );
        throw e;
      }
    });
  }
  return {
    threads,
    current,
    messages,
    suggestions,
    loading,
    cursor,
    busy,
    error,
    historyError,
    open,
    older,
    start,
    send,
    clearError: () => setError(""),
    stop: () => action.current?.abort(),
  };
}
