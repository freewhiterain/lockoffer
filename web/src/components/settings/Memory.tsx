"use client";

import { useEffect, useState, type FormEvent } from "react";
import Link from "next/link";
import { ArrowUpRight, Check, Pencil, RefreshCw, Trash2 } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { formatShortDate, topicLabel } from "@/lib/format";
import { Dialog, Loading, Notice } from "@/components/kit";
import { ConfirmRemoval, message, save, useAction, useResource } from "@/components/career/workflow";
import s from "./settings.module.css";

type Source = {
  id: string;
  source_type: string;
  version: number;
  reliability: number;
  occurred_at: string;
  is_superseded: boolean;
  content_preview: string;
};
type Issue = {
  id: string;
  title: string;
  topic_key: string;
  evidence_ids: string[];
  status: string;
  severity: string;
  correction_note: string | null;
  updated_at: string;
};
type Work = { job_id: string; status?: string; progress?: number };
type Report = { status: string; progress: number; error_message?: string };
const kind: Record<string, string> = {
  resume: "简历",
  resume_version: "简历版本",
  resume_fact: "简历经历",
  jd_target: "目标岗位",
  interview: "面试",
  interview_answer: "面试回答",
  mock_interview: "模拟面试",
  real_audio_review: "录音复盘",
  chat: "对话",
  chat_message: "对话消息",
  manual: "手动记录",
  library: "资料库",
  practice: "练习",
};
const states: Record<string, string> = {
  open: "待改进",
  recurred: "再次出现",
  resolved: "已解决",
  dismissed: "已忽略",
};
const levels: Record<string, string> = { high: "优先处理", medium: "一般", low: "低优先级" };

function useRecompute() {
  const [job, setJob] = useState<Work>();
  const [error, setError] = useState("");
  const [revision, setRevision] = useState(0);
  const [completed, setCompleted] = useState(0);
  const [progress, setProgress] = useState(0);
  const [success, setSuccess] = useState(false);
  useEffect(() => {
    if (!job) return;
    const controller = new AbortController();
    const id = job.job_id;
    let timer: ReturnType<typeof setTimeout>;
    async function check() {
      try {
        const report = await apiRequest<Report>("/jobs/" + id, { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (["completed", "succeeded", "success"].includes(report.status)) {
          setJob(undefined);
          setSuccess(true);
          setCompleted((n) => n + 1);
          return;
        }
        if (["failed", "cancelled", "canceled", "error"].includes(report.status)) {
          setJob(undefined);
          setError(report.error_message || "重算未完成，请重试");
          return;
        }
        if (!Number.isFinite(report.progress) || !report.status) throw new Error("暂时无法读取任务进度");
        setProgress(report.progress);
        timer = setTimeout(check, 1600);
      } catch (error) {
        if (!controller.signal.aborted) setError(message(error));
      }
    }
    void check();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [job, revision]);
  function start(work: Work) {
    setError("");
    setSuccess(false);
    setProgress(work.progress ?? 0);
    setJob(work);
  }
  return {
    start,
    completed,
    busy: !!job,
    indicator: error ? (
      <Notice
        retry={
          job
            ? () => {
                setError("");
                setRevision((v) => v + 1);
              }
            : undefined
        }
      >
        {error}
      </Notice>
    ) : job ? (
      <div role="status" className={s.progress}>
        正在重算记忆 <progress max={100} value={progress} aria-label="重算进度" /> {progress}%
      </div>
    ) : success ? (
      <span className={s.feedback} role="status">
        记忆重算完成
      </span>
    ) : null,
  };
}

export function Sources() {
  const sources = useResource<Source[]>("/memory/sources");
  const task = useAction();
  const recompute = useRecompute();
  const [target, setTarget] = useState<Source>();
  const [filter, setFilter] = useState("");
  const [history, setHistory] = useState(false);
  const all = sources.data ?? [];
  const types = Array.from(new Set(all.map((item) => item.source_type)));
  const visible = all.filter(
    (item) => (history || !item.is_superseded) && (!filter || item.source_type === filter),
  );
  const reload = sources.reload;
  useEffect(() => {
    if (recompute.completed) reload();
  }, [recompute.completed]);
  const disabled = recompute.busy || task.busy || sources.pending;
  return (
    <section className="stack">
      <header className="between">
        <div>
          <h2>记忆来源</h2>
          <p className="muted">查看参与分析的内容摘要。删除来源会重新计算相关考点。</p>
        </div>
        <button
          className="button secondary"
          disabled={disabled}
          onClick={() =>
            task.run(async () => {
              recompute.start(await save<Work>("/memory/recompute", "POST"));
            })
          }
        >
          <RefreshCw size={16} />
          {task.busy ? "提交中…" : "重新计算记忆"}
        </button>
      </header>
      {task.error && <Notice>{task.error}</Notice>}
      {recompute.indicator}
      {sources.error && <Notice retry={sources.reload}>{sources.error}</Notice>}
      {sources.pending && !sources.data && <Loading />}
      {sources.data && (
        <div className={"panel " + s.entries}>
          <div className={s.controls}>
            <select value={filter} aria-label="来源类型" onChange={(e) => setFilter(e.target.value)}>
              <option value="">全部来源</option>
              {types.map((type) => (
                <option key={type} value={type}>
                  {kind[type] ?? type}
                </option>
              ))}
            </select>
            <label className={s.check}>
              <input type="checkbox" checked={history} onChange={(e) => setHistory(e.target.checked)} />
              显示历史版本
            </label>
          </div>
          {visible.length === 0 && (
            <p className="empty">
              {all.length
                ? "没有符合筛选条件的来源"
                : "创建简历、收藏岗位或完成练习后，可以在这里查看来源。"}
            </p>
          )}
          {visible.map((source) => (
            <article key={source.id} className={s.source}>
              <div className="between">
                <div className="row">
                  <h3>
                    {kind[source.source_type] ?? source.source_type} · v{source.version}
                  </h3>
                  {source.is_superseded && <span className="badge">历史版本</span>}
                  <time className="muted" dateTime={source.occurred_at}>
                    {formatShortDate(source.occurred_at)}
                  </time>
                </div>
                <button
                  className="button ghost"
                  disabled={disabled}
                  onClick={() => {
                    task.clear();
                    setTarget(source);
                  }}
                >
                  <Trash2 size={15} />
                  删除来源
                </button>
              </div>
              <p>{source.content_preview || "无内容摘要"}</p>
              <span className="muted">来源可信度 {Math.round(source.reliability * 100)}%</span>
            </article>
          ))}
        </div>
      )}
      {target && (
        <ConfirmRemoval
          title={"删除这条" + (kind[target.source_type] ?? "记忆") + "来源？"}
          detail={
            "将移除此版本的记忆依据并重算，原始资料会保留。" +
            (target.content_preview ? "「" + target.content_preview.slice(0, 68) + "」" : "")
          }
          close={() => setTarget(undefined)}
          remove={async () => {
            const result = await save<Work>("/memory/sources/" + target.id, "DELETE");
            setTarget(undefined);
            setFilter("");
            sources.reload();
            recompute.start(result);
          }}
        />
      )}
    </section>
  );
}

function EditIssue({
  issue,
  dismiss,
  close,
  saved,
}: {
  issue: Issue;
  dismiss: boolean;
  close: () => void;
  saved: () => void;
}) {
  const action = useAction();
  const [note, setNote] = useState(issue.correction_note ?? "");
  function submit(event: FormEvent) {
    event.preventDefault();
    void action.run(async () => {
      if (!dismiss && !note.trim()) throw new Error("请填写纠正说明");
      await save(
        "/memory/issues/" + issue.id,
        "PATCH",
        dismiss ? { status: "dismissed" } : { correction_note: note.trim() },
      );
      saved();
    });
  }
  return (
    <Dialog title={dismiss ? "忽略此项？" : "补充纠正说明"} onClose={() => !action.busy && close()}>
      <form className="stack" onSubmit={submit}>
        <strong className={s.content}>{issue.title}</strong>
        {dismiss ? (
          <p>此项将移入“已忽略”，仍可通过状态筛选查看。</p>
        ) : (
          <label className="field">
            纠正说明
            <textarea
              data-initial-focus
              value={note}
              maxLength={1000}
              rows={5}
              required
              placeholder="写下需要更正的判断和依据"
              onChange={(e) => setNote(e.target.value)}
            />
          </label>
        )}
        {action.error && <Notice>{action.error}</Notice>}
        <div className={s.footer}>
          <button
            className="button secondary"
            data-initial-focus={dismiss ? "" : undefined}
            type="button"
            disabled={action.busy}
            onClick={close}
          >
            取消
          </button>
          <button className="button" disabled={action.busy}>
            {dismiss ? "确认忽略" : "保存说明"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export function Issues() {
  const [status, setStatus] = useState("");
  const [editing, setEditing] = useState<{ issue: Issue; dismiss: boolean }>();
  const [feedback, setFeedback] = useState("");
  const issues = useResource<Issue[]>("/memory/issues" + (status ? "?status=" + status : ""));
  return (
    <section className="stack">
      <header className="between">
        <div>
          <h2>待改进项</h2>
          <p className="muted">根据练习记录整理。你可以补充背景，或忽略不适用的判断。</p>
        </div>
        <div className={s.controls}>
          <select
            aria-label="问题状态"
            value={status}
            onChange={(e) => {
              setFeedback("");
              setStatus(e.target.value);
            }}
          >
            <option value="">全部状态</option>
            {Object.entries(states).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </div>
      </header>
      {feedback && (
        <span role="status" className={s.feedback}>
          {feedback}
        </span>
      )}
      {issues.error && <Notice retry={issues.reload}>{issues.error}</Notice>}
      {issues.pending && !issues.data && <Loading />}
      {issues.data && (
        <div className={"panel " + s.entries}>
          {!issues.data.length && (
            <p className="empty">{status ? "暂时没有此状态的问题" : "还没有需要改进的记录。"}</p>
          )}
          {issues.data.map((issue) => (
            <article key={issue.id} className={s.issue}>
              <div className="row">
                <span className="badge">{states[issue.status] ?? issue.status}</span>
                <span className={issue.severity === "high" ? s.priority : "muted"}>
                  {levels[issue.severity] ?? issue.severity}
                </span>
                <span className="muted">
                  {issue.evidence_ids.length} 条证据 · {formatShortDate(issue.updated_at)}
                </span>
              </div>
              <h3>{issue.title}</h3>
              {issue.correction_note && <p className={s.result}>{issue.correction_note}</p>}
              <div className="between">
                <Link
                  className={s.link}
                  href={"/interviews?focus=" + encodeURIComponent(issue.topic_key)}
                >
                  练习{topicLabel(issue.topic_key)}
                  <ArrowUpRight size={15} />
                </Link>
                <div className="row">
                  <button
                    className="button secondary"
                    disabled={issues.pending}
                    onClick={() => setEditing({ issue, dismiss: false })}
                  >
                    <Pencil size={14} />
                    纠正说明
                  </button>
                  {issue.status !== "dismissed" && (
                    <button
                      className="button ghost"
                      disabled={issues.pending}
                      onClick={() => setEditing({ issue, dismiss: true })}
                    >
                      <Check size={14} />
                      忽略此项
                    </button>
                  )}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}
      {editing && (
        <EditIssue
          {...editing}
          close={() => setEditing(undefined)}
          saved={() => {
            setFeedback(editing.dismiss ? "已忽略此项" : "纠正说明已保存");
            setEditing(undefined);
            issues.reload();
          }}
        />
      )}
    </section>
  );
}
