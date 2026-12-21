"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ArrowUpRight, Building2, ChevronRight, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { ROLE_OPTIONS } from "@/lib/format";
import type { ApplicationBoard, ApplicationCard } from "@/lib/types";
import { Loading, Notice } from "@/components/kit";
import { ApplicationResume, ApplicationResumePreview } from "@/components/career/ApplicationResume";
import { JobEditor, employment, type Job } from "@/components/career/JobEditor";
import {
  allCards,
  ConfirmRemoval,
  Pager,
  save,
  stageName,
  Status,
  useAction,
  useResource,
} from "@/components/career/workflow";
import css from "@/components/career/career.module.css";

type Page = { items: Job[]; total: number; page_size: number };
type AsyncJob = { id: string; job_type: string };
const empty = { q: "", role_category: "", employment_type: "" };

export default function JobsPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Jobs />
    </Suspense>
  );
}

function clearJobLink() {
  const url = new URL(window.location.href);
  if (!url.searchParams.has("job_id")) return;
  url.searchParams.delete("job_id");
  window.history.replaceState(null, "", url);
}

function Jobs() {
  const jobId = useSearchParams().get("job_id");
  const [filters, setFilters] = useState(empty);
  const [term, setTerm] = useState("");
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState("");
  const [dialog, setDialog] = useState<{ kind: "new" } | { kind: "edit" | "remove"; job: Job }>();
  const [pinned, setPinned] = useState<Job>();
  const [status, setStatus] = useState("");
  const [fresh, setFresh] = useState<ApplicationCard>();
  const [preview, setPreview] = useState<ApplicationCard>();
  const action = useAction();
  const params = new URLSearchParams({ ...filters, page: String(page), page_size: "12" });
  const jobs = useResource<Page>("/jobs?" + params);
  const board = useResource<ApplicationBoard>("/applications/board");
  const results = jobs.data?.items ?? [];
  const onPage = results.find((item) => item.id === jobId);
  const detail = useResource<Job | AsyncJob>(
    jobId && /^[\w-]+$/.test(jobId) && jobs.data && !onPage ? "/jobs/" + jobId : null,
  );
  // The same endpoint can return a background task instead of a saved job.
  const linked = detail.data?.id === jobId && !("job_type" in detail.data) &&
    typeof detail.data.company === "string" && typeof detail.data.title === "string" &&
    Array.isArray(detail.data.parsed_requirements) ? detail.data : undefined;
  const extra = jobId !== null ? linked : pinned;
  const items = extra && !results.some((item) => item.id === extra.id) ? [extra, ...results] : results;
  const job = jobId !== null ? onPage ?? linked : items.find((item) => item.id === selected) ?? items[0];
  const application =
    allCards(board.data).find((item) => item.job_id === job?.id) ??
    (fresh && fresh.job_id === job?.id ? fresh : null);
  const pages = Math.ceil((jobs.data?.total ?? 0) / 12);

  useEffect(() => {
    if (dialog) return;
    const timer = setTimeout(() => {
      if (term.trim() !== filters.q) {
        clearJobLink();
        setPinned(undefined);
        setStatus("");
        setPage(1);
        setFilters((current) => ({ ...current, q: term.trim() }));
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [term, filters.q, dialog]);

  function filter(values: Partial<typeof empty>) {
    clearJobLink();
    setFilters({ ...filters, ...values });
    setPinned(undefined);
    setPage(1);
    setStatus("");
  }
  function refresh(saved: Job) {
    if (dialog?.kind === "new") {
      setTerm("");
      filter(empty);
      if (saved.cached) setPinned(saved);
    } else if (linked) detail.reload();
    else if (pinned && pinned.id === saved.id) setPinned(saved);
    setSelected(saved.id);
    action.clear();
    setDialog(undefined);
    setStatus(saved.cached ? "这份描述已收录，未重复创建。" : "岗位已保存");
    jobs.reload();
  }
  function add(item: Job) {
    setStatus("");
    void action.run(async () => {
      const card = await save<ApplicationCard>("/applications", "POST", {
        job_id: item.id,
        stage: "wishlist",
      });
      setFresh(card);
      setStatus(item.company + " 已加入待投递");
      board.reload();
    });
  }
  return (
    <div className="page">
      <header className="heading">
        <h1>岗位收藏</h1>
        <div className="row">
          <Link className="button secondary" href="/board">
            投递看板
          </Link>
          <button className="button" onClick={() => setDialog({ kind: "new" })}>
            <Plus size={17} />
            收集岗位
          </button>
        </div>
      </header>
      <div className={css.filters}>
        <label className={css.search}>
          <Search size={17} />
          <input
            type="search"
            aria-label="搜索岗位"
            placeholder="搜索公司、职位或岗位描述"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
          />
        </label>
        <select
          aria-label="职位方向筛选"
          value={filters.role_category}
          onChange={(e) => filter({ role_category: e.target.value })}
        >
          <option value="">全部方向</option>
          <option value="unspecified">未指定</option>
          {ROLE_OPTIONS.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
        <select
          aria-label="用工类型筛选"
          value={filters.employment_type}
          onChange={(e) => filter({ employment_type: e.target.value })}
        >
          <option value="">全部类型</option>
          {Object.entries(employment).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      <Status text={status} />
      {jobs.error && <Notice retry={jobs.reload}>{jobs.error}</Notice>}
      {board.error && <Notice retry={board.reload}>{board.error}</Notice>}
      {action.error && <Notice>{action.error}</Notice>}
      {jobs.pending && !jobs.data && <Loading />}
      {jobs.data && jobId !== null && !job ? (
        detail.pending ? <Loading /> : (
          <div className="stack">
            <Notice retry={detail.error ? detail.reload : undefined}>
              {detail.error || "岗位链接无效，无法打开这个岗位。"}
            </Notice>
            <button className="button secondary" onClick={clearJobLink}>返回全部岗位</button>
          </div>
        )
      ) : jobs.data &&
        (!job ? (
          <div className={"panel empty " + css.empty}>
            {Object.values(filters).some(Boolean) || page > 1 ? (
              <>
                <h2>没有匹配的岗位</h2>
                <button
                  className="button secondary"
                  onClick={() => {
                    setTerm("");
                    filter(empty);
                  }}
                >
                  清除筛选
                </button>
              </>
            ) : (
              <>
                <Building2 size={32} />
                <h2>先收藏一个想去的岗位</h2>
                <p>从招聘描述中提取技能要求，定制简历，再开始针对性练习。</p>
                <button className="button" onClick={() => setDialog({ kind: "new" })}>
                  添加首个岗位
                </button>
              </>
            )}
          </div>
        ) : (
          <div className={css.inbox}>
            <div className="stack">
              <div className="row between">
                <strong>全部岗位 · {jobs.data.total}</strong>
                <span className="muted">
                  {linked ? "已置顶搜索结果" : items !== results ? "已置顶重复收录的岗位" : "最新收录优先"}
                </span>
              </div>
              <div className={css.mail} aria-label="岗位列表">
                {items.map((item) => (
                  <button
                    key={item.id}
                    aria-pressed={job.id === item.id}
                    onClick={() => {
                      if (item.id !== jobId) clearJobLink();
                      setSelected(item.id);
                      setStatus("");
                      action.clear();
                    }}
                  >
                    <span aria-hidden className={css.monogram}>
                      {item.company.slice(0, 1)}
                    </span>
                    <span>
                      <strong>{item.title}</strong>
                      <small>{[item.company, item.city].filter(Boolean).join(" · ")}</small>
                    </span>
                    <ChevronRight size={16} />
                  </button>
                ))}
              </div>
              <Pager
                page={page}
                pages={pages}
                go={(next) => {
                  clearJobLink();
                  setPinned(undefined);
                  setPage(next);
                  setStatus("");
                }}
              />
            </div>
            <article className="panel stack" key={job.id}>
              <div className="row between">
                <span className="eyebrow">{job.company}</span>
                <div className="row">
                  <button
                    className="button ghost"
                    disabled={jobs.pending}
                    onClick={() => setDialog({ kind: "edit", job })}
                  >
                    <Pencil size={15} />
                    编辑
                  </button>
                  <button
                    className="button ghost"
                    disabled={action.busy || jobs.pending}
                    aria-label="删除岗位"
                    onClick={() => setDialog({ kind: "remove", job })}
                  >
                    <Trash2 size={16} />
                  </button>
                </div>
              </div>
              <div>
                <h2>{job.title}</h2>
                <p className="muted">
                  {[
                    job.city,
                    ROLE_OPTIONS.find((option) => option.value === (job.role_key ?? job.role_category))?.label,
                    employment[job.employment_type],
                    job.salary_range,
                  ]
                    .filter(Boolean)
                    .join("　")}
                </p>
              </div>
              <div className="row">
                {application ? (
                  <>
                    <Link className="button" href={"/interviews?application_id=" + application.id}>
                      针对岗位模拟
                    </Link>
                    <Link className="badge" href="/board">
                      {stageName(application.stage)} <ArrowUpRight size={14} />
                    </Link>
                  </>
                ) : (
                  <button
                    className="button"
                    onClick={() => add(job)}
                    disabled={action.busy || !board.data || board.pending}
                  >
                    <Plus size={16} />
                    加入看板
                  </button>
                )}
                <Link className="button secondary" href={"/resumes?job_id=" + job.id}>
                  定制简历
                </Link>
              </div>
              {application && (
                <ApplicationResume card={application} preview={() => setPreview(application)} />
              )}
              <section className={css.divided}>
                <h3>岗位要求</h3>
                {job.parsed_requirements.length ? (
                  job.parsed_requirements.map((r, i) => (
                    <div className={css.line} key={i}>
                      <span className={r.must_have ? css.amber : "badge"}>
                        {r.must_have ? "必备" : "加分"}
                      </span>
                      <span>
                        {r.text}
                        <small>{r.skill_tag}</small>
                      </span>
                    </div>
                  ))
                ) : (
                  <p className="muted">暂无要求，可在编辑中补充。</p>
                )}
              </section>
              <details className={css.disclosure} open={!job.parsed_requirements.length}>
                <summary>招聘原文</summary>
                <p className={css.prose}>{job.raw_text}</p>
                {job.source_url && /^https?:\/\//i.test(job.source_url) && (
                  <a className="button secondary" target="_blank" rel="noreferrer" href={job.source_url}>
                    查看原网页
                    <ArrowUpRight size={14} />
                  </a>
                )}
              </details>
            </article>
          </div>
        ))}
      {preview && <ApplicationResumePreview card={preview} close={() => setPreview(undefined)} />}
      {(dialog?.kind === "new" || dialog?.kind === "edit") && (
        <JobEditor
          job={dialog.kind === "edit" ? dialog.job : undefined}
          saved={refresh}
          close={() => setDialog(undefined)}
        />
      )}
      {dialog?.kind === "remove" && (
        <ConfirmRemoval
          title={"删除「" + dialog.job.company + " · " + dialog.job.title + "」？"}
          detail="将同时删除这个岗位的投递记录、相关日程和冲刺包。定制简历、面试历史与聊天记录会保留。"
          close={() => setDialog(undefined)}
          remove={async () => {
            await save("/jobs/" + dialog.job.id, "DELETE");
            if (dialog.job.id === jobId) clearJobLink();
            if (dialog.job.id === pinned?.id) setPinned(undefined);
            if (page > 1 && items.length === 1) setPage(page - 1);
            jobs.reload();
            board.reload();
            setDialog(undefined);
            setStatus("已删除岗位");
          }}
        />
      )}
    </div>
  );
}
