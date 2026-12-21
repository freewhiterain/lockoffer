"use client";

import React, { Suspense, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { ApiError } from "@/lib/api";
import Preview from "@/components/resumes/Preview";
import { JobPicker, message, post } from "@/components/resumes/ResumeTools";
import {
  RESUME_TEMPLATES,
  SAMPLE_RESUME_CONTENT,
  type DocumentRecord,
} from "@/components/resumes/templates";
import css from "@/components/resumes/resume.module.css";

export default function NewResumePage() {
  return (
    <Suspense fallback={<Loading />}>
      <Create />
    </Suspense>
  );
}

function Create() {
  const router = useRouter();
  const params = useSearchParams();
  const [title, setTitle] = useState("我的简历");
  const [job, setJob] = useState(params.get("job_id") || "");
  const [resolvedJob, setResolvedJob] = useState("");
  const [unavailable, setUnavailable] = useState<string[]>([]);
  const [template, setTemplate] = useState(
    () =>
      RESUME_TEMPLATES.find((item) => item.id === params.get("template")) || RESUME_TEMPLATES[0],
  );
  const [sample, setSample] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const canCreate = !busy && !!title.trim() && (!job || job === resolvedJob);

  async function create(event: React.FormEvent) {
    event.preventDefault();
    if (!canCreate) return;
    setBusy(true);
    setError("");
    try {
      const record = await post<DocumentRecord>("/resumes", {
        title: title.trim(),
        template_id: template.id,
        target_job_id: job || null,
        content_json: sample ? SAMPLE_RESUME_CONTENT : undefined,
      });
      router.replace(`/resumes/${record.id}`);
    } catch (e) {
      if (job && e instanceof ApiError && e.status === 404) {
        setUnavailable((previous) => [...previous, job]);
        setResolvedJob("");
        setError(`${message(e)}。请改选其他岗位或选择“暂不关联岗位”。`);
      } else setError(message(e));
      setBusy(false);
    }
  }

  return (
    <div className="page">
      <header className="heading">
        <h1>新建简历</h1>
        <Link href="/resumes" className="button ghost">
          <ArrowLeft size={16} /> 我的简历
        </Link>
      </header>
      <div className={css.spread}>
        <form className="panel stack" onSubmit={create}>
          <label className="field">
            标题
            <input
              value={title}
              autoComplete="off"
              onChange={(e) => setTitle(e.target.value)}
              required
              maxLength={120}
            />
          </label>
          <JobPicker
            value={job}
            disabled={busy}
            unavailable={unavailable}
            onResolved={setResolvedJob}
            onChange={(id) => {
              setError("");
              setJob(id);
            }}
          />
          <fieldset className="stack">
            <legend>选择版式</legend>
            <div className={css.grid}>
              {RESUME_TEMPLATES.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={css.choice}
                  aria-pressed={template.id === item.id}
                  onClick={() => setTemplate(item)}
                >
                  {item.name}
                </button>
              ))}
            </div>
            <p className="muted">{template.description}</p>
          </fieldset>
          <label className="row">
            <input type="checkbox" checked={sample} onChange={(e) => setSample(e.target.checked)} />{" "}
            填入示例经历，稍后自行替换
          </label>
          {error && <Notice>{error}</Notice>}
          <button className="button" disabled={!canCreate}>
            {busy ? "正在创建…" : sample ? "从示例开始" : "创建空白简历"}
          </button>
        </form>
        <div className={css.mat}>
          <p className="muted">版式示例 · {template.name}</p>
          <Preview content={SAMPLE_RESUME_CONTENT} templateId={template.id} thumbnail />
        </div>
      </div>
    </div>
  );
}
