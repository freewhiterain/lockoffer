"use client";

import React, { Suspense, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowLeft, Expand } from "lucide-react";
import { Dialog, Loading } from "@/components/kit";
import Preview from "@/components/resumes/Preview";
import { RESUME_TEMPLATES, SAMPLE_RESUME_CONTENT } from "@/components/resumes/templates";
import css from "@/components/resumes/resume.module.css";

export default function TemplatesPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Gallery />
    </Suspense>
  );
}

function Gallery() {
  const job = useSearchParams().get("job_id");
  const [filter, setFilter] = useState("全部");
  const [selected, setSelected] = useState<(typeof RESUME_TEMPLATES)[number]>();
  const filters = ["全部", ...new Set(RESUME_TEMPLATES.flatMap((template) => template.roles))];
  const createUrl = (template: string) =>
    `/resumes/new?template=${template}${job ? `&job_id=${encodeURIComponent(job)}` : ""}`;
  return (
    <div className="page">
      <header className="heading">
        <div>
          <h1>简历模板</h1>
          <p>使用同一份示例对照版式，编辑时也可以换模板。</p>
        </div>
        <Link
          className="button secondary"
          href={job ? `/resumes?job_id=${encodeURIComponent(job)}` : "/resumes"}
        >
          <ArrowLeft size={16} /> 我的简历
        </Link>
      </header>
      <div className={`tabs ${css.filter}`} role="group" aria-label="适合方向">
        {filters.map((role) => (
          <button key={role} aria-pressed={role === filter} onClick={() => setFilter(role)}>
            {role}
          </button>
        ))}
      </div>
      <div className={css.library}>
        {RESUME_TEMPLATES.filter(
          (t) => filter === "全部" || t.roles.some((role) => role === filter),
        ).map((t) => (
          <article key={t.id} className={css.cover}>
            <div className={css.mini}>
              <Preview
                content={SAMPLE_RESUME_CONTENT}
                thumbnail
                paperId={`sample-${t.id}`}
                templateId={t.id}
              />
              <button
                className={css.expand}
                aria-label={`预览${t.name}`}
                onClick={() => setSelected(t)}
              >
                <Expand size={17} />
              </button>
            </div>
            <div className={css.caption}>
              <h2>{t.name}</h2>
              <p className="muted">{t.description}</p>
              <div className={`between ${css.tools}`}>
                <button className="button ghost" onClick={() => setSelected(t)}>
                  完整预览
                </button>
                <Link className="button" href={createUrl(t.id)}>
                  用此模板创建
                </Link>
              </div>
            </div>
          </article>
        ))}
      </div>
      {selected && (
        <Dialog wide title={selected.name} onClose={() => setSelected(undefined)}>
          <div className="stack">
            <div className="between">
              <span className="muted">适合 {selected.roles.join("、")}</span>
              <Link className="button" href={createUrl(selected.id)}>
                用此模板创建
              </Link>
            </div>
            <div className={css.mat}>
              <Preview content={SAMPLE_RESUME_CONTENT} templateId={selected.id} />
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
