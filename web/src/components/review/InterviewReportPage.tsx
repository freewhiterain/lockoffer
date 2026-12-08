"use client";

import React, { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowLeft, ArrowRight, Check, CircleAlert, LoaderCircle, RotateCcw, Sparkles } from "lucide-react";

import ReviewCharts from "@/components/charts/ReviewCharts";
import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import type { ApplicationBoard, ApplicationCard } from "@/lib/career";
import type { AudioReviewTurn, InterviewSessionReportResponse } from "@/lib/reviews";

interface InterviewReportPageProps {
  sessionId: string;
}

interface ChecklistSaveResponse {
  asked_topics: string[];
  notes: string;
  updated_at: string;
  memory_job_id: string;
}

type TurnFilter = "all" | "weak";

function stageLabel(stage: string): string {
  const labels: Record<string, string> = {
    wishlist: "待投递", applied: "已投递", written_test: "笔试", interview_1: "一面",
    interview_2: "二面", interview_2_3: "二面 / 三面", interview_3: "三面", hr: "HR 面", offer: "Offer",
  };
  return labels[stage] ?? "面试复盘";
}

function shortDate(value: string | null): string {
  if (!value) return "最近一场";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "最近一场";
  return new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "short", day: "numeric" }).format(date);
}

function ReportTurn({ turn, sessionId }: { turn: AudioReviewTurn; sessionId: string }) {
  const weak = turn.score < 65;
  return (
    <details className={`review-turn${weak ? " is-weak" : ""}`}>
      <summary>
        <span className="review-turn-number">Q{String(turn.turn_index).padStart(2, "0")}</span>
        <span className="review-turn-question">{turn.question_text}</span>
        <span className={`review-turn-score${weak ? " is-weak" : ""}`}>{turn.score}<small> / 100</small></span>
        {weak && <span className="review-turn-weak-badge">待加强</span>}
      </summary>
      <div className="review-turn-body">
        <div className="review-turn-meta"><span>{turn.topic_label}</span>{turn.used_fallback && <span>稳健评分</span>}</div>
        {turn.followups.length > 0 && <section className="review-turn-followups"><h4>面试官追问</h4><ol>{turn.followups.map((question, index) => <li key={`${index}-${question}`}>{question}</li>)}</ol></section>}
        <section className="review-turn-answer"><h4>你的回答</h4><p>{turn.answer_text || "本题未作答。"}</p></section>
        {turn.quote_verified && turn.quote && <section className="review-turn-quote"><h4>原话证据 · 已核验</h4><blockquote>“{turn.quote}”</blockquote></section>}
        {turn.strengths.length > 0 && <section className="review-turn-notes is-strength"><h4>回答亮点</h4><ul>{turn.strengths.map((item) => <li key={item}>{item}</li>)}</ul></section>}
        {turn.blindspots.length > 0 && <section className="review-turn-notes is-blindspot"><h4>下一次可以补充</h4><ul>{turn.blindspots.map((item) => <li key={item}>{item}</li>)}</ul></section>}
        <section className="review-turn-reference"><h4>参考答题方向</h4><p>{turn.reference_answer}</p></section>
        {weak && <Link className="review-retry-button" href={`/interviews/${sessionId}`}><RotateCcw size={14} /> 打开二刷练习 <ArrowRight size={14} /></Link>}
      </div>
    </details>
  );
}

export default function InterviewReportPage({ sessionId }: InterviewReportPageProps) {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [payload, setPayload] = useState<InterviewSessionReportResponse | null>(null);
  const [application, setApplication] = useState<ApplicationCard | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<TurnFilter>("all");
  const [checkedTopics, setCheckedTopics] = useState<string[]>([]);
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      setLoading(false);
      return () => { cancelled = true; };
    }
    setToken(session.access_token);
    setLoading(true);
    setError(null);
    void apiRequest<InterviewSessionReportResponse>(`/interviews/sessions/${sessionId}/report`, { accessToken: session.access_token })
      .then((loaded) => {
        if (cancelled) return;
        setPayload(loaded);
        setCheckedTopics(loaded.post_checklist?.asked_topics ?? []);
        setNotes(loaded.post_checklist?.notes ?? "");
        if (loaded.session.application_id) {
          void apiRequest<ApplicationBoard>("/applications/board", { accessToken: session.access_token })
            .then((board) => {
              if (cancelled) return;
              const match = board.columns.flatMap((column) => column.items).find((item) => item.id === loaded.session.application_id);
              if (match) setApplication(match);
            })
            .catch(() => undefined);
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof ApiError ? cause.message : "复盘报告暂时无法载入，请重试。");
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [router, sessionId]);

  const report = payload?.report;
  const realInterview = payload?.session.session_kind === "real_audio_review";
  const weakTurns = useMemo(() => report?.turns.filter((turn) => turn.score < 65) ?? [], [report]);
  const visibleTurns = useMemo(
    () => filter === "weak" ? weakTurns : report?.turns ?? [],
    [filter, report, weakTurns],
  );
  const checklistOptions = useMemo(() => {
    if (!report) return [];
    const topics = new Map(report.topic_radar.map((topic) => [topic.topic_key, topic.topic_label]));
    for (const key of payload?.post_checklist?.asked_topics ?? []) if (!topics.has(key)) topics.set(key, key);
    return [...topics.entries()].map(([key, label]) => ({ key, label }));
  }, [payload?.post_checklist?.asked_topics, report]);

  async function saveChecklist() {
    if (!payload || !token || saving) return;
    if (checkedTopics.length === 0) {
      setSaveError("请至少勾选一个本场实际考点。");
      return;
    }
    setSaving(true);
    setSaveError(null);
    setSaveMessage(null);
    try {
      const saved = await apiRequest<ChecklistSaveResponse>(`/interviews/sessions/${sessionId}/post-checklist`, {
        method: "POST",
        accessToken: token,
        body: JSON.stringify({ asked_topics: checkedTopics, notes }),
      });
      setCheckedTopics(saved.asked_topics);
      setNotes(saved.notes);
      setPayload((current) => current ? {
        ...current,
        post_checklist: { asked_topics: saved.asked_topics, notes: saved.notes, updated_at: saved.updated_at },
      } : current);
      setSaveMessage("面后考点已保存，记忆正在校准。");
    } catch (cause) {
      setSaveError(cause instanceof ApiError ? cause.message : "保存失败，请稍后重试。");
    } finally {
      setSaving(false);
    }
  }

  if (loading) return <main className="review-report-state" aria-live="polite"><LoaderCircle className="review-report-loader" size={20} />正在载入复盘报告…</main>;
  if (error || !payload || !report) return <main className="review-report-state"><CircleAlert size={20} /><p role="alert">{error ?? "复盘报告暂不可用。"}</p><button onClick={() => window.location.reload()} type="button">重新载入</button><Link href="/reviews">返回录音复盘</Link></main>;

  const sessionTitle = application
    ? `${application.company} · ${stageLabel(application.stage)}`
    : realInterview ? "真实面试录音复盘" : "模拟面试复盘";
  const scoreDelta = report.previous_score === null ? null : report.overall_score - report.previous_score;
  const savedAt = payload.post_checklist?.updated_at ? shortDate(payload.post_checklist.updated_at) : null;

  return (
    <main className="review-report-page">
      <div className="review-report-back-row"><Link href={realInterview ? "/reviews" : "/interviews"}><ArrowLeft size={15} />返回{realInterview ? "录音复盘" : "模拟面试"}</Link><span>{shortDate(payload.session.completed_at ?? payload.session.created_at)}</span></div>
      <header className="review-report-hero">
        <div className="review-report-title-block">
          <p className="review-eyebrow"><span /> INTERVIEW REVIEW</p>
          <div className="review-report-title-row"><h1>本场面试复盘</h1><span className={`review-source-badge${realInterview ? " is-real" : " is-simulated"}`}>{realInterview ? "真实面试 · 权重 1.0" : "模拟面试 · 权重 0.8"}</span></div>
          <p className="review-report-context">{sessionTitle}<span aria-hidden="true">·</span>{report.turns.length} 道问答</p>
          <p className="review-report-verdict">{report.verdict_label}</p>
          <div className="review-speech-pills"><span>{report.speech_stats.duration_min} 分钟</span><span>{report.speech_stats.words_per_min} 字/分</span><span>{report.speech_stats.followup_count} 次追问</span></div>
        </div>
        <div className="review-report-score-card">
          <span>本场总分</span>
          <div><strong aria-label={`本场总分 ${report.overall_score} 分`}>{report.overall_score}</strong><small>/ 100</small></div>
          {scoreDelta !== null ? <span className={`review-score-delta${scoreDelta >= 0 ? " is-positive" : " is-negative"}`}>{scoreDelta >= 0 ? "+" : ""}{scoreDelta} 分 <small>较上一场</small></span> : <span className="review-score-previous">首次记录</span>}
        </div>
        <button className="review-report-primary-action" disabled={weakTurns.length === 0} onClick={() => router.push(`/interviews/${payload.session.id}`)} type="button"><Sparkles size={16} />一键二刷这 {weakTurns.length} 道失分题<ArrowRight size={15} /></button>
      </header>

      <div className="review-report-dashboard">
        <ReviewCharts report={report} />
        <section className="review-memory-card">
          <header><span className="review-icon-tile"><Check size={17} /></span><div><p className="review-eyebrow">MEMORY UPDATE</p><h2>长期记忆更新</h2></div><span className="review-reliability">来源可靠度 {payload.source_reliability.toFixed(1)}</span></header>
          {report.memory_updates.length > 0 ? <ul>{report.memory_updates.map((item) => <li key={item.topic_key}><div><strong>{item.topic_label}</strong><small>{item.delta_text}</small></div><span className="review-memory-change">{item.before}<b>→</b>{item.after}</span></li>)}</ul> : <p className="review-memory-empty">本场暂未产生新的长期记忆变化，更多证据会在后续练习中逐步累积。</p>}
        </section>
      </div>

      <section className="review-turns-section">
        <header className="review-turns-header"><div><p className="review-eyebrow">QUESTION BY QUESTION</p><h2>逐题深挖</h2><p>保留可核验的原话证据，找到下一次可以直接练习的细节。</p></div><div className="review-turn-filter" role="group" aria-label="题目筛选"><button aria-pressed={filter === "all"} onClick={() => setFilter("all")} type="button">全部 <span>{report.turns.length}</span></button><button aria-pressed={filter === "weak"} onClick={() => setFilter("weak")} type="button">仅看未达标 <span>{weakTurns.length}</span></button></div></header>
        <div className="review-turn-list" aria-live="polite">
          {visibleTurns.map((turn) => <ReportTurn key={turn.turn_index} sessionId={payload.session.id} turn={turn} />)}
          {visibleTurns.length === 0 && <p className="review-empty-turns">{filter === "weak" ? "本场没有低于目标线的题目，保持这份状态。" : "当前报告暂无逐题内容。"}</p>}
        </div>
      </section>

      {realInterview && (
        <section className="review-checklist-card">
          <header><span className="review-icon-tile"><Check size={17} /></span><div><p className="review-eyebrow">AFTER INTERVIEW</p><h2>面后考点确认</h2><p>勾选面试中实际出现的考点，帮助长期记忆获得更准确的反馈。</p></div>{savedAt && <span className="review-checklist-saved">已保存 · {savedAt}</span>}</header>
          {checklistOptions.length > 0 ? <fieldset className="review-topic-options"><legend>本场实际被问到的考点</legend>{checklistOptions.map(({ key, label }) => <label key={key}><input checked={checkedTopics.includes(key)} onChange={() => { setCheckedTopics((current) => current.includes(key) ? current.filter((item) => item !== key) : [...current, key]); setSaveMessage(null); }} type="checkbox" /><span className="review-custom-check"><Check size={12} /></span>{label}</label>)}</fieldset> : <p className="review-memory-empty">当前报告没有可确认的考点。</p>}
          <label className="review-notes-label" htmlFor="review-post-notes">补充说明 <span>可选</span></label>
          <textarea id="review-post-notes" aria-label="补充面后复盘" maxLength={2000} onChange={(event) => { setNotes(event.target.value); setSaveMessage(null); }} placeholder="记录面试官特别关注的方向，或你希望之后重点练习的内容。" value={notes} />
          <div className="review-checklist-footer"><span>{notes.length} / 2000</span><div>{saveError && <p className="review-inline-error" role="alert">{saveError}</p>}{saveMessage && <p className="review-save-success" role="status"><Check size={14} />{saveMessage}</p>}<button className="review-save-checklist" disabled={saving || checklistOptions.length === 0} onClick={() => void saveChecklist()} type="button">{saving ? <><LoaderCircle size={15} className="review-report-loader" />正在保存</> : "保存面后考点"}</button></div></div>
        </section>
      )}
    </main>
  );
}
