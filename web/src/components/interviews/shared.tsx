"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { ROLE_OPTIONS } from "@/lib/format";

export const roles = [...ROLE_OPTIONS, { value: "behavior", label: "通用行为" }];
export const levels = ["基础", "进阶", "挑战"];

export function message(error: unknown) {
  return error instanceof Error && error.message ? error.message : "请求没有完成，请稍后重试。";
}

export function post<T>(path: string, body?: unknown) {
  return apiRequest<T>(path, { method: "POST", body: JSON.stringify(body) });
}

export function useData<T>(path: string | null) {
  const [state, setState] = useState<{ key: string; data?: T; error?: string }>();
  const [version, setVersion] = useState(0);
  const reload = useCallback(() => setVersion((n) => n + 1), []);
  const key = path + "#" + version;
  const replace = useCallback((data: T) => {
    setState((previous) => previous?.key === key ? { key, data } : previous);
  }, [key]);
  useEffect(() => {
    if (!path) {
      setState(undefined);
      return;
    }
    const controller = new AbortController();
    apiRequest<T>(path, { signal: controller.signal }).then(
      (data) => {
        if (!controller.signal.aborted) setState({ key, data });
      },
      (e) => {
        if (!controller.signal.aborted) setState({ key, error: message(e) });
      },
    );
    return () => controller.abort();
  }, [path, key]);
  return {
    data: state?.key === key ? state.data : undefined,
    error: state?.key === key ? state.error : undefined,
    reload,
    replace,
  };
}

export function useTask() {
  const locked = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = useCallback(async (action: () => Promise<void>) => {
    if (locked.current) return;
    locked.current = true;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(message(err));
    } finally {
      locked.current = false;
      setBusy(false);
    }
  }, []);
  return { run, busy, error, clearError: () => setError("") };
}

export type Result<T> = { items: T[]; total: number; page: number; page_size: number };

export function Pager({
  result,
  onPage,
}: {
  result: Pick<Result<unknown>, "page" | "page_size" | "total">;
  onPage: (page: number) => void;
}) {
  const { total, page, page_size } = result;
  const pages = Math.max(1, Math.ceil(total / page_size));
  if (pages === 1 && page === 1) return null;
  return (
    <nav aria-label="分页" className="row between">
      <button
        className="button secondary"
        aria-label="上一页"
        disabled={page <= 1}
        onClick={() => onPage(page - 1)}
      >
        <ChevronLeft size={16} />
      </button>
      <small className="muted">
        第 {page} / {pages} 页
      </small>
      <button
        className="button secondary"
        aria-label="下一页"
        disabled={page >= pages}
        onClick={() => onPage(page + 1)}
      >
        <ChevronRight size={16} />
      </button>
    </nav>
  );
}
