"use client";

import React, { Suspense, useEffect, useState, useTransition } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Copy, FilePlus2, LayoutTemplate, PencilLine, Star, Trash2 } from "lucide-react";

import { Dialog, Loading, Notice } from "@/components/kit";
import {
  ImportButton,
  importFile,
  message,
  post,
  tailored,
  useResumeTarget,
} from "@/components/resumes/ResumeTools";
import { RESUME_TEMPLATES, type DocumentRecord } from "@/components/resumes/templates";
import Preview from "@/components/resumes/Preview";
import css from "@/components/resumes/resume.module.css";
import { apiRequest } from "@/lib/api";
import { formatShortDate } from "@/lib/format";

export default function ResumesPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Documents />
    </Suspense>
  );
}

function Documents() {
  const router = useRouter();
  const jobId = useSearchParams().get("job_id");
  const { target, error: jobError, retry: retryJob } = useResumeTarget(jobId);
  const [resumes, setResumes] = useState<DocumentRecord[]>();
  const [reload, setReload] = useState(0);
  const [loading, setLoading] = useState(true);
  const [listError, setListError] = useState("");
  const [query, setQuery] = useState("");
  const [remove, setRemove] = useState<DocumentRecord>();
  const [failure, setFailure] = useState<{ message: string; primaryId?: string }>();
  const [operation, setOperation] = useState("");
  const [navigating, startNavigation] = useTransition();
  const busy = !!operation || navigating || loading;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setListError("");
    apiRequest<DocumentRecord[]>("/resumes", { signal: controller.signal })
      .then((items) => {
        if (!controller.signal.aborted) setResumes(items);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setListError(message(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [reload]);

  async function act(label: string, action: () => Promise<string | void>, primaryId?: string) {
    if (busy) return;
    setFailure(undefined);
    setOperation(label);
    try {
      const next = await action();
      if (next) startNavigation(() => router.push(`/resumes/${next}`));
    } catch (e) {
      setFailure({ message: message(e), primaryId });
    } finally {
      setOperation("");
    }
  }

  function makePrimary(id: string) {
    void act("正在切换主简历", async () => {
      const primary = await apiRequest<DocumentRecord>(`/resumes/${id}/primary`, { method: "PUT" });
      setResumes((current) =>
        current?.map((item) => ({ ...item, is_primary: item.id === primary.id })),
      );
    }, id);
  }

  function closeDelete() {
    if (busy) return;
    setRemove(undefined);
    setFailure(undefined);
  }

  const retryPrimary = failure?.primaryId;
  const filtered = resumes?.filter((record) =>
    [record.title, record.target_job?.company, record.target_job?.title]
      .join(" ")
      .toLowerCase()
      .includes(query.trim().toLowerCase()),
  );
  const postfix = jobId ? `?job_id=${encodeURIComponent(jobId)}` : "";
  return (
    <div className="page">
      <header className="heading">
        <div>
          <h1>我的简历</h1>
          <p>可导入 PDF、DOCX、Markdown 或 TXT，文件不超过 10 MB。</p>
        </div>
        <div className="row">
          <Link className="button ghost" href={`/templates${postfix}`}>
            <LayoutTemplate size={16} /> 浏览模板
          </Link>
          <ImportButton
            disabled={busy || (!!jobId && !target)}
            onFile={(file) =>
              void act("正在导入", async () => (await importFile(file, target?.id)).id)
            }
          />
          <Link className="button" href={`/resumes/new${postfix}`}>
            <FilePlus2 size={16} /> 新建简历
          </Link>
        </div>
      </header>
      {target && (
        <section className={`panel between ${css.target}`}>
          <div>
            <h2>
              {target.company} · {target.title}
            </h2>
            <p>导入的新简历会关联这个岗位。也可以创建定制副本，保留原稿。</p>
          </div>
          <Link className="button secondary" href="/resumes">
            退出定制
          </Link>
        </section>
      )}
      {jobError && (
        <Notice retry={retryJob}>
          {jobError}
          <Link className="button ghost" href="/resumes">
            退出定制
          </Link>
        </Notice>
      )}
      {listError && (
        <Notice retry={busy ? undefined : () => setReload((n) => n + 1)}>
          简历列表加载失败。{listError}
        </Notice>
      )}
      {failure && !remove && (
        <Notice retry={retryPrimary && !busy ? () => makePrimary(retryPrimary) : undefined}>
          {failure.message}
          {!retryPrimary && (
            <button
              type="button"
              className="button ghost"
              disabled={busy}
              onClick={() => {
                setFailure(undefined);
                setReload((n) => n + 1);
              }}
            >
              刷新简历列表
            </button>
          )}
        </Notice>
      )}
      {operation && <div role="status">{operation}…</div>}
      {resumes && resumes.length > 0 && (
        <div className="between">
          <strong>共 {resumes.length} 份</strong>
          <input
            className={css.search}
            type="search"
            aria-label="查找简历"
            placeholder="查找标题、公司或岗位"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>
      )}
      {loading && <Loading />}
      {filtered?.length === 0 && (
        <section className="panel stack">
          <h2>{query ? "没有匹配的简历" : "准备第一份简历"}</h2>
          {query ? (
            <button className="button secondary" onClick={() => setQuery("")}>
              清除筛选
            </button>
          ) : (
            <div className="row">
              <Link href={`/resumes/new${postfix}`} className="button">
                从空白页开始
              </Link>
              <Link href={`/templates${postfix}`} className="button secondary">
                从模板开始
              </Link>
            </div>
          )}
        </section>
      )}
      <div className={css.library}>
        {filtered?.map((item) => {
          const template = RESUME_TEMPLATES.find((t) => t.id === item.template_id);
          return (
            <article key={item.id} className={css.cover}>
              <div className={css.mini}>
                <Preview
                  thumbnail
                  paperId={`resume-${item.id}`}
                  content={item.content_json}
                  templateId={item.template_id}
                  styleConfig={item.style_config}
                />
                <Link
                  href={`/resumes/${item.id}`}
                  className={css.expand}
                  aria-label={`编辑 ${item.title}`}
                />
              </div>
              <div className={css.caption}>
                <div className="between">
                  <h2>{item.title}</h2>
                  {item.is_primary ? (
                    <span className="badge">
                      <Star size={13} fill="currentColor" /> 主简历
                    </span>
                  ) : (
                    <button
                      type="button"
                      className="button ghost"
                      aria-label={`将${item.title}设为主简历`}
                      disabled={busy}
                      onClick={() => makePrimary(item.id)}
                    >
                      <Star size={15} /> 设为主简历
                    </button>
                  )}
                </div>
                <p className="muted">
                  {template?.name} · v{item.version} · {formatShortDate(item.updated_at)}
                </p>
                <p>
                  {item.target_job
                    ? `${item.target_job.company} · ${item.target_job.title}`
                    : "通用简历"}
                </p>
                {!!item.pending_suggestions_count && (
                  <Link href={`/resumes/${item.id}?review=1`}>
                    {item.pending_suggestions_count} 条建议待处理
                  </Link>
                )}
                <div className={`between ${css.tools}`}>
                  <div className="row">
                    <button
                      type="button"
                      className="icon-button"
                      title="复制简历"
                      aria-label={`复制 ${item.title}`}
                      disabled={busy}
                      onClick={() =>
                        void act(
                          "正在复制",
                          async () =>
                            (await post<DocumentRecord>(`/resumes/${item.id}/duplicate`)).id,
                        )
                      }
                    >
                      <Copy size={16} />
                    </button>
                    <button
                      type="button"
                      className="icon-button"
                      title="删除简历"
                      aria-label={`删除 ${item.title}`}
                      disabled={busy}
                      onClick={() => {
                        setFailure(undefined);
                        setRemove(item);
                      }}
                    >
                      <Trash2 size={16} />
                    </button>
                  </div>
                  {target ? (
                    <button
                      className="button"
                      disabled={busy}
                      onClick={() =>
                        void act(
                          "正在创建定制副本",
                          async () => (await tailored(item.id, target.id)).resume.id + "?review=1",
                        )
                      }
                    >
                      创建定制副本
                    </button>
                  ) : (
                    <Link className="button secondary" href={`/resumes/${item.id}`}>
                      <PencilLine size={15} /> 继续编辑
                    </Link>
                  )}
                </div>
              </div>
            </article>
          );
        })}
      </div>
      {remove && (
        <Dialog title="删除简历" onClose={closeDelete}>
          <div className="stack">
            <p>删除「{remove.title}」后，历史版本和建议也会一并删除，无法恢复。</p>
            {failure && <Notice>{failure.message}</Notice>}
            <div className="row">
              <button
                className="button secondary"
                disabled={busy}
                onClick={closeDelete}
              >
                取消
              </button>
              <button
                className="button danger"
                disabled={busy}
                onClick={() =>
                  void act("正在删除", async () => {
                    await apiRequest(`/resumes/${remove.id}`, { method: "DELETE" });
                    setResumes((current) => current?.filter((item) => item.id !== remove.id));
                    setRemove(undefined);
                    if (remove.is_primary) setReload((n) => n + 1);
                  })
                }
              >
                确认删除
              </button>
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
