"use client";

import React, { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Clock, RotateCcw } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import { ApiError } from "@/lib/api";
import { formatShortDate } from "@/lib/format";
import type { InterviewSessionPayload, InterviewTurn } from "@/lib/types";
import { Pager, post, type Result, useData, useTask } from "./shared";
import s from "./practice.module.css";

const statusLabels = { pending: "待二刷", needs_practice: "继续练习", passed: "已通过" };
type Status = keyof typeof statusLabels;
type Mistake = {
  turn_id: string;
  session_id: string;
  question_text: string;
  topic_label: string;
  initial_score: number;
  retry_score: number | null;
  status: Status;
  improvements: string[];
  used_fallback: boolean;
  action: { body?: unknown } | null;
};
type QueueItem = {
  topic_key: string;
  topic_label: string;
  reasons: string[];
  review_at: string;
  due: boolean;
  practice: unknown;
  mastery_score: number;
};
type Comparison = {
  turn_id?: string;
  retry_score: number;
  diff_summary: string | null;
  initial_answer: string;
  retry_answer: string;
  retry_evaluation?: unknown;
};

function savedComparison(turn?: InterviewTurn): Comparison | undefined {
  if (
    typeof turn?.retry_answer_text !== "string" || !turn.retry_answer_text.trim() ||
    typeof turn.answer_text !== "string" || typeof turn.retry_score !== "number"
  ) return;
  return {
    turn_id: turn.id,
    retry_score: turn.retry_score,
    diff_summary: turn.retry_diff_summary,
    initial_answer: turn.answer_text,
    retry_answer: turn.retry_answer_text,
    retry_evaluation: turn.evaluation?.retry_evaluation,
  };
}

function improvements(evaluation: unknown) {
  if (!evaluation || typeof evaluation !== "object" || !("improvements" in evaluation)) return [];
  const tips = evaluation.improvements;
  return Array.isArray(tips) ? tips.filter((tip): tip is string => typeof tip === "string") : [];
}

function Retry({ item, close }: { item: Mistake; close: (completed: boolean) => void }) {
  const path = "/interviews/turns/" + item.turn_id + "/retry";
  const [answer, setAnswer] = useState("");
  const [localQuestion, setLocalQuestion] = useState("");
  const [confirmed, setConfirmed] = useState<Comparison>();
  const [checking, setChecking] = useState<"start" | "submit">();
  const { run, error, busy } = useTask();
  const history = item.status !== "pending";
  const querying = history || !!checking;
  const snapshot = useData<InterviewSessionPayload>(
    querying ? "/interviews/sessions/" + item.session_id : null,
  );
  const session = snapshot.data;
  const turn = session?.session?.id === item.session_id && Array.isArray(session.turns)
    ? session.turns.find((row) => row?.id === item.turn_id)
    : undefined;
  const question = turn?.retry_question_text || localQuestion;
  const result = confirmed ?? savedComparison(turn);
  const tips = improvements(result?.retry_evaluation);
  const differentDraft = result && answer.trim() && result.retry_answer.trim() !== answer.trim();
  const loading = querying && !snapshot.error && session === undefined;
  const pending = !history && turn?.retry_answer_text === null && turn.retry_score === null;
  const readError = snapshot.error || (
    session !== undefined && !pending && !result ? "未找到这道题的完整二刷记录。" : ""
  );
  const blocked = busy || loading || !!readError;

  function attempt(step: "start" | "submit") {
    if (blocked || history || result) return;
    void run(async () => {
      try {
        if (step === "start") {
          const data = await post<{ turn_id?: string; retry_question_text: string }>(path + "/start");
          if (data?.retry_question_text?.trim() && (!data.turn_id || data.turn_id === item.turn_id)) {
            setLocalQuestion(data.retry_question_text);
            return;
          }
        } else {
          const { comparison } = await post<{ comparison: Comparison }>(path + "/submit", {
            answer_text: answer.trim(),
          });
          if (
            typeof comparison?.retry_score === "number" &&
            typeof comparison.initial_answer === "string" &&
            comparison.retry_answer === answer.trim() &&
            (!comparison.turn_id || comparison.turn_id === item.turn_id)
          ) return setConfirmed(comparison);
        }
      } catch (cause) {
        // 50301 explicitly means grading failed before the answer was saved.
        if (cause instanceof ApiError && (
          cause.code === 50301 || (cause.status < 500 && ![408, 409].includes(cause.status))
        )) throw cause;
      }
      // A lost receipt or another tab may have consumed this one-time retry.
      // Only read the session until the user explicitly chooses to write again.
      if (step === "submit") setLocalQuestion(question);
      setChecking(step);
      snapshot.reload();
    });
  }

  const dismiss = () => !busy && close(!!result);
  return (
    <Dialog title={"二刷 · " + item.topic_label} onClose={dismiss} wide>
      <div className="stack">
        <div className={s.callout}>
          <small>初答 {item.initial_score} 分</small>
          <p className={s.answer}>{item.question_text}</p>
        </div>
        {error && <Notice>{error}</Notice>}
        {loading && <Loading />}
        {readError && <Notice retry={snapshot.reload}>{readError}</Notice>}
        {!result && !blocked && !error && checking && (
          checking === "submit" ? (
            <Notice retry={snapshot.reload}>
              暂未查到二刷结果，草稿已保留。可重试查询，确认后再提交。
            </Notice>
          ) : !question && (
            <Notice retry={snapshot.reload}>暂未查到二刷题目，可重试查询或重新生成。</Notice>
          )
        )}
        {result ? (
          <>
            {differentDraft && (
              <>
                <Notice>这道题已保存了不同的二刷回答。下方对比使用已保存的回答。</Notice>
                <details>
                  <summary>查看本次草稿</summary>
                  <p className={s.answer}>{answer}</p>
                </details>
              </>
            )}
            <div className={s.callout}>
              <strong>重答 {result.retry_score} 分</strong>
              {question && <p className={s.answer}>{question}</p>}
              {result.diff_summary && <p>{result.diff_summary}</p>}
            </div>
            <div className={s.pair}>
              <div>
                <h3>初答</h3>
                <p className={s.answer}>{result.initial_answer}</p>
              </div>
              <div>
                <h3>重答</h3>
                <p className={s.answer}>{result.retry_answer}</p>
              </div>
            </div>
            {tips.length > 0 && (
              <div className="stack">
                <h3>下次可以这样改</h3>
                {tips.map((value, i) => (
                  <p key={i}>{value}</p>
                ))}
              </div>
            )}
            <button className="button" onClick={dismiss}>
              回到错题本
            </button>
          </>
        ) : history ? null : !question ? (
          <>
            <p>换一种问法，试着讲清你如何做出判断、采取行动和验证结果。每题可二刷一次。</p>
            <button
              className="button"
              disabled={blocked}
              onClick={() => attempt("start")}
            >
              {busy ? "出题中…" : "生成二刷题"}
            </button>
          </>
        ) : (
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              if (answer.trim()) attempt("submit");
            }}
          >
            <h3>{question}</h3>
            <label className="field">
              你的回答
              <textarea
                autoFocus
                disabled={busy || loading}
                rows={6}
                required
                maxLength={10000}
                value={answer}
                onChange={(e) => setAnswer(e.target.value)}
              />
            </label>
            <button className="button" disabled={blocked || !answer.trim()}>
              {busy ? "正在比较…" : "提交并对比"}
            </button>
          </form>
        )}
      </div>
    </Dialog>
  );
}

function Mistakes({ start, busy }: { start: (body: unknown) => void; busy: boolean }) {
  const [status, setStatus] = useState<Status>("pending");
  const [page, setPage] = useState(1);
  const [retry, setRetry] = useState<Mistake>();
  const { data, reload, error } = useData<Result<Mistake> & { counts: Record<Status, number> }>(
    "/interviews/mistakes?status=" + status + "&page=" + page + "&page_size=10",
  );
  return (
    <>
      <div className="row">
        {(Object.keys(statusLabels) as Status[]).map((key) => (
          <button
            className={"button " + (status === key ? "" : "secondary")}
            aria-pressed={key === status}
            key={key}
            onClick={() => {
              setStatus(key);
              setPage(1);
            }}
          >
            {statusLabels[key]} {data?.counts[key]}
          </button>
        ))}
      </div>
      <p className="muted">
        收录初答低于 75 分的有效作答。二刷后仍未达标的题目，建议换一道同考点的题继续练习。
      </p>
      {error ? (
        <Notice retry={reload}>{error}</Notice>
      ) : !data ? (
        <Loading />
      ) : (
        <>
          {!data.items.length && <p className="empty">这个分组暂无题目。</p>}
          <div className={s.rows}>
            {data.items.map((item) => (
              <article className={s.item} key={item.turn_id}>
                <div className="between">
                  <span className="badge">{item.topic_label}</span>
                  <span className="muted">
                    初答 {item.initial_score} 分{item.used_fallback ? "（规则评分）" : ""}
                    {item.retry_score != null ? " · 二刷 " + item.retry_score + " 分" : ""}
                  </span>
                </div>
                <h3>{item.question_text}</h3>
                {item.improvements.map((tip, i) => (
                  <p className="muted" key={i}>
                    {tip}
                  </p>
                ))}
                <div className="row">
                  {item.status === "pending" ? (
                    <button className="button" onClick={() => setRetry(item)}>
                      <RotateCcw size={15} />
                      二刷这道题
                    </button>
                  ) : (
                    <button className="button secondary" onClick={() => setRetry(item)}>
                      查看二刷对比
                    </button>
                  )}
                  {item.status !== "pending" && item.action?.body ? (
                    <button
                      className="button"
                      disabled={busy}
                      onClick={() => start(item.action?.body)}
                    >
                      专项练习
                    </button>
                  ) : null}
                  <Link href={"/interviews/" + item.session_id + "/report"} className={s.link}>
                    原始报告
                    <ArrowRight size={15} />
                  </Link>
                </div>
              </article>
            ))}
          </div>
          <Pager result={data} onPage={setPage} />
        </>
      )}
      {retry && (
        <Retry
          item={retry}
          close={(completed) => {
            setRetry(undefined);
            if (retry.status !== "pending") return;
            if (completed && data?.items.length === 1 && page > 1) setPage(page - 1);
            else reload();
          }}
        />
      )}
    </>
  );
}

function Queue({ start, busy }: { start: (body: unknown) => void; busy: boolean }) {
  const { data, error, reload } = useData<{ items: QueueItem[]; total: number; due_count: number }>(
    "/memory/review-queue?limit=50",
  );
  if (error) return <Notice retry={reload}>{error}</Notice>;
  if (!data) return <Loading />;
  return (
    <>
      <div className="between">
        <h2 className={s.headingIcon}>
          <Clock />
          到期复习 · {data.due_count}
        </h2>
        <span className="muted">
          共 {data.total} 个考点{data.total > 50 ? "，优先展示前 50 个" : ""}
        </span>
      </div>
      {!data.items.length ? (
        <p className="empty">暂无复习任务。完成模拟面试后，可在这里看到建议练习的考点和日期。</p>
      ) : (
        <div className={s.rows}>
          {data.items.map((item) => (
            <article className={s.item} key={item.topic_key}>
              <div className="between">
                <h3>{item.topic_label}</h3>
                <span className={item.due ? s.warn : "muted"}>
                  {formatShortDate(item.review_at)} 复习
                </span>
              </div>
              <p className="muted">
                掌握度 {item.mastery_score} · {item.reasons.join(" · ")}
              </p>
              <div className="row">
                <button className="button" disabled={busy} onClick={() => start(item.practice)}>
                  练一道题
                </button>
                <Link
                  className={s.link}
                  href={"/question-bank?focus=" + encodeURIComponent(item.topic_key)}
                >
                  看相关题目
                </Link>
              </div>
            </article>
          ))}
        </div>
      )}
    </>
  );
}

export default function Revisit({ mistakes }: { mistakes: boolean }) {
  const router = useRouter();
  const { busy, error, run } = useTask();
  const start = (body: unknown) =>
    void run(async () => {
      const { session } = await post<{ session: { id: string } }>("/interviews/sessions", body);
      router.push("/interviews/" + session.id);
    });
  return (
    <section className="panel stack">
      {error && <Notice>{error}</Notice>}
      {mistakes ? <Mistakes start={start} busy={busy} /> : <Queue start={start} busy={busy} />}
    </section>
  );
}
