"use client";

import { useEffect, useRef, useState } from "react";
import { Check, ChevronLeft, ChevronRight } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { STAGE_OPTIONS } from "@/lib/format";
import type { ApplicationBoard } from "@/lib/types";
import { Dialog, Notice } from "@/components/kit";
import css from "./career.module.css";

export function message(error: unknown) {
  return error instanceof Error ? error.message : "请求未完成，请稍后重试";
}

export function useResource<T>(url: string | null) {
  const [revision, bump] = useState(0);
  const [result, setResult] = useState<{ url: string; revision: number; value?: T; error?: string }>();
  useEffect(() => {
    if (!url) return;
    const abort = new AbortController();
    apiRequest<T>(url, { signal: abort.signal }).then(
      (value) => {
        if (!abort.signal.aborted) setResult({ url, revision, value });
      },
      (error) => {
        if (!abort.signal.aborted) setResult({ url, revision, error: message(error) });
      },
    );
    return () => abort.abort();
  }, [url, revision]);
  const current = result?.url === url && result?.revision === revision ? result : undefined;
  return {
    data: current?.value ?? (!current && result?.url === url ? result.value : undefined),
    error: current?.error,
    pending: !!url && !current,
    reload: () => bump((value) => value + 1),
  };
}

export function useAction() {
  const active = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const clear = () => setError("");

  async function run(action: () => Promise<void>) {
    if (active.current) return;
    active.current = true;
    setBusy(true);
    clear();
    try {
      await action();
    } catch (cause) {
      setError(message(cause));
    } finally {
      active.current = false;
      setBusy(false);
    }
  }
  return { busy, error, clear, run };
}

export function save<T = unknown>(
  url: string,
  method: "PATCH" | "POST" | "PUT" | "DELETE",
  data?: unknown,
) {
  return apiRequest<T>(url, { method, body: data === undefined ? undefined : JSON.stringify(data) });
}

export function localInput(iso: string | Date) {
  const value = new Date(iso);
  return new Date(value.getTime() - value.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

export function allCards(board?: ApplicationBoard) {
  return board?.columns.flatMap((column) => column.items) ?? [];
}

export function stageName(stage: string) {
  return STAGE_OPTIONS.find((item) => item.value === stage)?.label ?? stage;
}

export function Status({ text }: { text: string }) {
  return (
    text && (
      <div role="status" className={css.status}>
        <Check size={16} />
        {text}
      </div>
    )
  );
}

export function ConfirmRemoval({
  title,
  detail,
  remove,
  close,
}: {
  title: string;
  detail: string;
  remove: () => Promise<void>;
  close: () => void;
}) {
  const action = useAction();
  return (
    <Dialog title={title} onClose={() => !action.busy && close()}>
      <div className="stack">
        <p className={css.content}>{detail}</p>
        {action.error && <Notice>{action.error}</Notice>}
        <div className={css.actions}>
          <button className="button secondary" data-initial-focus disabled={action.busy} onClick={close}>
            取消
          </button>
          <button className="button danger" disabled={action.busy} onClick={() => action.run(remove)}>
            确认删除
          </button>
        </div>
      </div>
    </Dialog>
  );
}

export function Pager({ page, pages, go }: { page: number; pages: number; go: (page: number) => void }) {
  if (pages < 2) return null;
  return (
    <nav aria-label="分页" className={css.actions}>
      <button
        aria-label="上一页"
        className="button secondary"
        disabled={page <= 1}
        onClick={() => go(page - 1)}
      >
        <ChevronLeft size={16} />
      </button>
      <span>
        {page} / {pages}
      </span>
      <button
        aria-label="下一页"
        className="button secondary"
        disabled={page >= pages}
        onClick={() => go(page + 1)}
      >
        <ChevronRight size={16} />
      </button>
    </nav>
  );
}
