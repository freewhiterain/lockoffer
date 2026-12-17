"use client";
import { useEffect, useState } from "react";
import { apiRequest } from "@/lib/api";
export function useResource<T>(path: string) {
  const [state, setState] = useState<{
    path: string;
    data?: T;
    error?: string;
  }>({ path });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    apiRequest<T>(path, { signal: controller.signal })
      .then((data) => {
        if (!controller.signal.aborted) setState({ path, data });
      })
      .catch((e) => {
        if (!controller.signal.aborted)
          setState({
            path,
            error: e instanceof Error ? e.message : "加载失败",
          });
      });
    return () => controller.abort();
  }, [path, attempt]);
  return {
    ...(state.path === path ? state : {}),
    retry: () => {
      setState({ path });
      setAttempt((n) => n + 1);
    },
  };
}
