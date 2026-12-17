"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import {
  ArrowLeft,
  ArrowUpRight,
  Check,
  ChevronDown,
  Flag,
  MessagesSquare,
  RotateCcw,
} from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import ReportCharts, { type Breakdown } from "@/components/interviews/ReportCharts";
import { post, useData, useTask } from "@/components/interviews/shared";
import s from "@/components/interviews/practice.module.css";
import { formatShortDate, INTERVIEW_TYPE_LABELS, topicLabel } from "@/lib/format";
import type { InterviewReportPayload } from "@/lib/types";

type Turn = {
  turn_index: number;
  topic_key: string;
  topic_label: string;
  question_text: string;
  answer_text: string;
  followups?: string[];
  score: number;
  strengths?: string[];
  blindspots?: string[];
  reference_answer?: string;
  quote?: string;
  quote_verified?: boolean;
  used_fallback?: boolean;
};
type Payload = Omit<InterviewReportPayload, "report" | "turns"> & {
  report: Breakdown & {
    overall_score: number;
    previous_score?: number | null;
    is_demo?: boolean;
    verdict_label: string;
    speech_stats?: {
      duration_min: number | null;
      words_per_min: number | null;
      followup_count: number;
      unavailable_reason?: string;
    };
    memory_updates?: Array<{ topic_key: string; topic_label: string; delta_text: string }>;
    answered_count?: number;
    turns: Turn[];
  };
};

function Checklist({ data }: { data: Payload }) {
  const initial = data.post_checklist;
  const [topics, setTopics] = useState(initial?.asked_topics ?? []);
  const [notes, setNotes] = useState(initial?.notes ?? "");
  const [saved, setSaved] = useState(Boolean(initial));
  const { busy, error, run } = useTask();
  const labels = new Map(data.report.turns.map((t) => [t.topic_key, t.topic_label]));
  for (const key of initial?.asked_topics ?? [])
    if (!labels.has(key)) labels.set(key, topicLabel(key));
  if (!labels.size) return null;
  return (
    <form
      className="panel stack"
      onSubmit={(event) => {
        event.preventDefault();
        if (!topics.length) return;
        void run(async () => {
          await post("/interviews/sessions/" + data.session.id + "/post-checklist", {
            asked_topics: topics,
            notes: notes.trim(),
          });
          setSaved(true);
        });
      }}
    >
      <div className="between">
        <h2>面后考点确认</h2>
        {saved && (
          <span className="badge" role="status">
            <Check size={14} />
            已保存
          </span>
        )}
      </div>
      <fieldset disabled={busy}>
        <legend>勾选实际聊到的考点，作为下次复习的依据。</legend>
        <div className="row">
          {Array.from(labels, ([key, label]) => (
            <label key={key}>
              <input
                type="checkbox"
                value={key}
                checked={topics.includes(key)}
                onChange={(e) => {
                  setTopics(e.target.checked ? [...topics, key] : topics.filter((k) => k !== key));
                  setSaved(false);
                }}
              />
              {label}
            </label>
          ))}
        </div>
      </fieldset>
      <label className="field">
        面试补充记录
        <textarea
          rows={3}
          disabled={busy}
          maxLength={2000}
          value={notes}
          onChange={(e) => {
            setNotes(e.target.value);
            setSaved(false);
          }}
          placeholder="还被追问了什么？有哪些细节下次想讲得更好？"
        />
      </label>
      {error && <Notice>{error}</Notice>}
      <div className="between">
        <small className="muted">
          {topics.length ? notes.length + " / 2000" : "至少勾选一个考点"}
        </small>
        <button className="button" disabled={!topics.length || saved || busy}>
          {busy ? "保存中…" : "保存面后记录"}
        </button>
      </div>
    </form>
  );
}

function Feedback({ turn }: { turn: Turn }) {
  return (
    <div className={"stack " + s.feedback}>
      {turn.used_fallback && <small className={s.warn}>本题使用规则评分，仅供参考。</small>}
      {!!turn.followups?.length && (
        <div>
          <h3>追问记录</h3>
          {turn.followups.map((question, i) => (
            <p key={i}>
              {i + 1}. {question}
            </p>
          ))}
        </div>
      )}
      <div>
        <h3>你的回答</h3>
        <p className={s.answer}>{turn.answer_text || "本题未作答。"}</p>
      </div>
      {turn.quote_verified && turn.quote && (
        <blockquote className={s.quote}>{turn.quote}</blockquote>
      )}
      {!!turn.strengths?.length && (
        <div>
          <h3 className={s.score}>做得好的地方</h3>
          {turn.strengths.map((text, i) => (
            <p key={i}>{text}</p>
          ))}
        </div>
      )}
      {!!turn.blindspots?.length && (
        <div>
          <h3 className={s.warn}>下次可以补充</h3>
          {turn.blindspots.map((text, i) => (
            <p key={i}>{text}</p>
          ))}
        </div>
      )}
      {turn.reference_answer && (
        <div className={s.callout}>
          <h3>参考思路</h3>
          <p className={s.answer}>{turn.reference_answer}</p>
        </div>
      )}
      {turn.topic_key !== "unclassified" && (
        <div className="row">
          <Link className={s.link} href={"/interviews?focus=" + encodeURIComponent(turn.topic_key)}>
            <RotateCcw size={15} />
            练习这个考点
          </Link>
          <Link
            className={s.link}
            href={"/question-bank?focus=" + encodeURIComponent(turn.topic_key)}
          >
            相关题目
            <ArrowUpRight size={15} />
          </Link>
        </div>
      )}
    </div>
  );
}

function Report({ data }: { data: Payload }) {
  const { session, report } = data;
  const audio = session.session_kind === "real_audio_review";
  const [weak, setWeak] = useState(false);
  const [expanded, setExpanded] = useState<number[]>([]);
  const prompts = useRef(new Map<number, HTMLButtonElement>());
  const turns = report.turns ?? [];
  const filtered = turns.filter((t) => !weak || t.score < 75);
  const delta = report.previous_score == null ? null : report.overall_score - report.previous_score;
  const speech = report.speech_stats;
  function select(index: number) {
    setWeak(false);
    setExpanded((list) => (list.includes(index) ? list : [...list, index]));
    window.requestAnimationFrame(() => {
      const target = prompts.current.get(index);
      target?.focus({ preventScroll: true });
      target?.scrollIntoView?.({ block: "start" });
    });
  }
  return (
    <div className={"page " + s.workspace}>
      <header className="heading">
        <div className="stack">
          <Link className={s.link} href={audio ? "/reviews" : "/interviews?tab=history"}>
            <ArrowLeft size={16} />
            {audio ? "返回录音复盘" : "返回面试记录"}
          </Link>
          <h1>
            {audio
              ? "录音复盘报告"
              : (INTERVIEW_TYPE_LABELS[session.interview_type] || "模拟面试") + "报告"}
          </h1>
        </div>
        <div className="row">
          <Link className="button secondary" href="/interviews?tab=mistakes">
            错题二刷
          </Link>
          <Link className="button" href="/interviews?tab=review">
            查看复习计划
          </Link>
        </div>
      </header>
      {report.is_demo && (
        <div className={s.callout + " " + s.amber}>
          演示转写仅用于体验，结果不会写入你的面试记忆。
        </div>
      )}
      <section className={"panel " + s.summary}>
        <div>
          <small className="muted">综合得分</small>
          <div className={s.bigScore}>
            <b>{report.overall_score}</b> / 100
          </div>
          {delta != null && (
            <small className={s.stamp}>
              较上次 {delta > 0 ? "+" : ""}
              {delta} 分
            </small>
          )}
        </div>
        <div className="stack">
          <div className="row muted">
            <span>{formatShortDate(session.completed_at ?? session.created_at)}</span>
            {data.source_reliability != null && (
              <span>来源可信度 {Math.round(data.source_reliability * 100)}%</span>
            )}
          </div>
          <h2>{report.verdict_label}</h2>
          <div className="row">
            <span className={s.stamp}>
              <MessagesSquare size={16} />
              {report.answered_count == null
                ? turns.length + " 道问题"
                : "已答 " + report.answered_count + " / " + turns.length + " 题"}
            </span>
            {speech && <span>追问 {speech.followup_count} 次</span>}
            {speech?.duration_min != null && <span>{speech.duration_min} 分钟</span>}
            {speech?.words_per_min != null && <span>{speech.words_per_min} 字/分</span>}
            {speech?.unavailable_reason && (
              <small className="muted">{speech.unavailable_reason}</small>
            )}
          </div>
        </div>
      </section>
      <ReportCharts report={report} onSelect={select} />
      <section className="panel stack">
        <div className="between">
          <h2>逐题复盘</h2>
          <button
            className={weak ? "button" : "button secondary"}
            aria-pressed={weak}
            onClick={() => setWeak(!weak)}
          >
            <Flag size={15} />
            仅看低于 75 分
          </button>
        </div>
        <div className={s.rows}>
          {filtered.map((turn) => {
            const index = turn.turn_index,
              open = expanded.includes(index);
            return (
              <article key={index}>
                <button
                  ref={(node) => {
                    if (node) prompts.current.set(index, node);
                    else prompts.current.delete(index);
                  }}
                  className={s.turn}
                  aria-expanded={open}
                  onClick={() =>
                    setExpanded((list) =>
                      open ? list.filter((i) => i !== index) : [...list, index],
                    )
                  }
                >
                  <span className={s.number}>{String(index).padStart(2, "0")}</span>
                  <span>
                    <small className="muted">{turn.topic_label}</small>
                    <strong>{turn.question_text}</strong>
                  </span>
                  <span className={turn.score >= 65 ? s.score : s.warn}>{turn.score} 分</span>
                  <ChevronDown size={16} />
                </button>
                {open && <Feedback turn={turn} />}
              </article>
            );
          })}
        </div>
        {!filtered.length && (
          <p className="empty">{weak ? "本场没有低于 75 分的题目。" : "没有可回看的回答。"}</p>
        )}
      </section>
      {!!report.memory_updates?.length && (
        <section className="panel stack">
          <h2>长期记忆更新</h2>
          <div className={s.rows}>
            {report.memory_updates.map((update) => (
              <div className={s.lineItem} key={update.topic_key}>
                <strong>{update.topic_label}</strong>
                <span>{update.delta_text}</span>
              </div>
            ))}
          </div>
        </section>
      )}
      {audio && !report.is_demo && <Checklist data={data} />}
    </div>
  );
}

export default function InterviewReportPage() {
  const { sessionId } = useParams<{ sessionId: string }>();
  const { data, reload, error } = useData<Payload>("/interviews/sessions/" + sessionId + "/report");
  if (error)
    return (
      <div className="page">
        <Notice retry={reload}>{error}</Notice>
        <Link className={s.link} href="/interviews?tab=history">
          返回面试记录
        </Link>
      </div>
    );
  return data ? <Report key={sessionId} data={data} /> : <Loading />;
}
