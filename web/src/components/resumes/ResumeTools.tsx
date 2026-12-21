"use client";

import React, { useEffect, useRef, useState } from "react";
import { FileUp } from "lucide-react";
import { Notice } from "@/components/kit";
import { apiRequest } from "@/lib/api";
import type { DocumentRecord, Target } from "./templates";

export function message(error: unknown) {
  return error instanceof Error ? error.message : "操作未完成，请稍后重试。";
}

export function post<T>(path: string, data?: unknown) {
  return apiRequest<T>(path, { method: "POST", body: JSON.stringify(data) });
}

export function tailored(id: string, jobId: string) {
  return post<{ resume: DocumentRecord }>(`/resumes/${id}/create-tailored-copy`, { job_id: jobId });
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

export function JobPicker({
  value,
  onChange,
  label = "目标岗位",
}: {
  value: string;
  onChange: (id: string) => void;
  label?: string;
}) {
  const [jobs, setJobs] = useState<Target[]>([]);
  const [page, setPage] = useState(1);
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);
  const [more, setMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const original = useRef(value);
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
      let items = data.items;
      if (page === 1 && original.current && !items.some((item) => item.id === original.current)) {
        const selected = await apiRequest<Target>(
          `/jobs/${encodeURIComponent(original.current)}`,
          options,
        );
        items = [selected, ...items];
      }
      if (controller.signal.aborted) return;
      setJobs((previous) =>
        page === 1 ? items : [...previous, ...items.filter((item) => item.id !== original.current)],
      );
      setMore(data.total > page * 100);
    }
    load()
      .catch((e) => {
        if (!controller.signal.aborted) setError(message(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [page, attempt]);

  return (
    <div className="field">
      <label className="field">
        {label}
        <select value={value} onChange={(e) => onChange(e.target.value)}>
          <option value="">暂不关联岗位</option>
          {value && !jobs.some((item) => item.id === value) && (
            <option value={value}>{loading ? "正在读取岗位…" : "未找到该岗位"}</option>
          )}
          {jobs.map((item) => (
            <option key={item.id} value={item.id}>
              {item.company} · {item.title}
            </option>
          ))}
        </select>
      </label>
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
