"use client";

import React, { useEffect, useRef, useState } from "react";
import { FileUp } from "lucide-react";
import { Notice } from "@/components/kit";
import { apiRequest } from "@/lib/api";
import type { Analysis } from "./resumeMatch";
import type { DocumentRecord, Target } from "./templates";

export function message(error: unknown) {
  return error instanceof Error ? error.message : "操作未完成，请稍后重试。";
}

export function post<T>(path: string, data?: unknown) {
  return apiRequest<T>(path, { method: "POST", body: JSON.stringify(data) });
}

export function tailored(id: string, jobId: string, analysis?: Analysis) {
  return post<{ resume: DocumentRecord }>(`/resumes/${id}/create-tailored-copy`, {
    job_id: jobId,
    previous_match: analysis?.copy_proof ? analysis : undefined,
  });
}

export function ImportButton({
  disabled,
  onFile,
}: {
  disabled: boolean;
  onFile: (file: File) => void;
}) {
  const picker = useRef<HTMLInputElement>(null);
  return (
    <>
      <input
        hidden
        ref={picker}
        disabled={disabled}
        type="file"
        accept=".pdf,.docx,.md,.txt"
        aria-label="选择简历文件"
        onChange={(event) => {
          const file = event.currentTarget.files?.[0];
          if (file && !disabled) onFile(file);
          event.currentTarget.value = "";
        }}
      />
      <button
        type="button"
        className="button secondary"
        disabled={disabled}
        onClick={() => picker.current?.click()}
      >
        <FileUp size={16} /> 导入新简历
      </button>
    </>
  );
}

export async function importFile(file: File, targetJobId?: string) {
  if (file.size > 10 * 1024 * 1024) throw new Error("请上传 10 MB 以内的简历。");
  const form = new FormData();
  form.append("file", file);
  if (targetJobId) form.append("target_job_id", targetJobId);
  return apiRequest<DocumentRecord>("/resumes/import", { method: "POST", body: form });
}

export function useResumeTarget(id: string | null) {
  const [result, setResult] = useState<{ id: string; job?: Target; error?: string }>();
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    setResult(undefined);
    if (!id) return;
    const controller = new AbortController();
    apiRequest<Target>(`/jobs/${encodeURIComponent(id)}`, { signal: controller.signal })
      .then((job) => {
        if (controller.signal.aborted) return;
        // This endpoint also returns asynchronous task records.
        if (job.id !== id || !job.title || !job.company) throw new Error("未找到该岗位");
        setResult({ id, job });
      })
      .catch((error) => {
        if (!controller.signal.aborted) setResult({ id, error: message(error) });
      });
    return () => controller.abort();
  }, [id, attempt]);
  const current = result?.id === id ? result : undefined;
  return {
    target: current?.job,
    error: current?.error,
    retry: () => setAttempt((n) => n + 1),
  };
}

export function JobPicker({
  value,
  onChange,
  onResolved,
  unavailable,
  disabled,
  label = "目标岗位",
}: {
  value: string;
  onChange: (id: string) => void;
  onResolved?: (id: string) => void;
  unavailable?: string[];
  disabled?: boolean;
  label?: string;
}) {
  const [jobs, setJobs] = useState<Target[]>();
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    setLoading(true);
    setError("");
    async function load() {
      const data = await apiRequest<{ items: Target[]; total: number }>(
        `/jobs?page_size=100&page=${page}`,
        options,
      );
      if (controller.signal.aborted) return;
      setJobs((previous = []) => {
        const combined = new Map(previous.map((job) => [job.id, job]));
        for (const job of data.items) combined.set(job.id, job);
        return [...combined.values()];
      });
      setMore(data.total > page * 100);
    }
    load()
      .catch((e) => {
        if (controller.signal.aborted) return;
        setError(message(e));
        setJobs((previous) => previous ?? []);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [page, attempt]);

  const listed = jobs?.some((job) => job.id === value);
  const lookup = useResumeTarget(jobs && !listed ? value : null);
  const selected = lookup.target;
  useEffect(() => {
    if (selected) setJobs((items = []) => [selected, ...items.filter((j) => j.id !== selected.id)]);
  }, [selected]);
  const resolved = listed && !unavailable?.includes(value) ? value : "";
  useEffect(() => onResolved?.(resolved), [onResolved, resolved]);

  return (
    <div className="field">
      <label className="field">
        {label}
        <select disabled={disabled} value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">暂不关联岗位</option>
          {value && !listed && (
            <option value={value} disabled>
              {lookup.error ? "无法读取该岗位" : "正在读取岗位…"}
            </option>
          )}
          {jobs?.map((item) => (
            <option key={item.id} value={item.id} disabled={unavailable?.includes(item.id)}>
              {item.company} · {item.title}
              {unavailable?.includes(item.id) && "（已失效）"}
            </option>
          ))}
        </select>
      </label>
      {lookup.error && (
        <Notice retry={lookup.retry}>
          {lookup.error}。请改选其他岗位或选择“暂不关联岗位”。
        </Notice>
      )}
      {error ? (
        <Notice retry={() => setAttempt((i) => i + 1)}>{error}</Notice>
      ) : (
        more && (
          <button
            type="button"
            className="button ghost"
            disabled={loading}
            onClick={() => setPage((i) => i + 1)}
          >
            加载更多岗位
          </button>
        )
      )}
    </div>
  );
}
