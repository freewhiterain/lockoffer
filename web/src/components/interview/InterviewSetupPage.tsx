"use client";

import { ArrowRight, CalendarClock, CircleHelp, Mic2, Play, Sparkles, Timer } from "lucide-react";
import { useRouter } from "next/navigation";
import React, { useEffect, useMemo, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import {
  interviewTypeLabel,
  previewInterviewStrategy,
  type InterviewApplicationOption,
  type InterviewHomeSummary,
  type InterviewMode,
  type InterviewSessionPayload,
  type InterviewType,
} from "@/lib/interviews";

interface ApplicationBoardResponse {
  columns: Array<{ items: InterviewApplicationOption[] }>;
}

const interviewTypes: InterviewType[] = ["tech_1", "tech_2", "comprehensive", "hr"];

function formatSessionDate(value: string | null | undefined): string {
  if (!value) return "近期练习";
  const date = new Date(value);
  if (Number.isNaN(date.getTime()) || date.getUTCFullYear() < 2000) return "近期练习";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export default function InterviewSetupPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [overview, setOverview] = useState<InterviewHomeSummary | null>(null);
  const [applications, setApplications] = useState<InterviewApplicationOption[]>([]);
  const [applicationId, setApplicationId] = useState("");
  const [interviewType, setInterviewType] = useState<InterviewType>("tech_1");
  const [mode, setMode] = useState<InterviewMode>("text");
  const [totalQuestions, setTotalQuestions] = useState(6);
  const [daysInput, setDaysInput] = useState("21");
  const [loading, setLoading] = useState(true);
  const [starting, setStarting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      setLoading(false);
      return () => { cancelled = true; };
    }
    setToken(session.access_token);
    void Promise.all([
      apiRequest<InterviewHomeSummary>("/interviews", { accessToken: session.access_token })
        .then((result) => { if (!cancelled) setOverview(result); })
        .catch((cause: unknown) => {
          if (!cancelled) setError(cause instanceof ApiError ? cause.message : "面试记录暂时无法载入");
        }),
      apiRequest<ApplicationBoardResponse>("/applications/board", { accessToken: session.access_token })
        .then((board) => {
          if (!cancelled) setApplications(board.columns.flatMap((column) => column.items));
        })
        .catch(() => { if (!cancelled) setApplications([]); }),
    ]).finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [router]);

  const daysUntil = daysInput.trim() === "" ? null : Number(daysInput);
  const strategy = useMemo(
    () => previewInterviewStrategy(Number.isFinite(daysUntil) ? daysUntil : null),
    [daysUntil],
  );

  async function startSession() {
    if (!token || starting) return;
    setStarting(true);
    setError(null);
    try {
      const created = await apiRequest<InterviewSessionPayload>("/interviews/sessions", {
        method: "POST",
        accessToken: token,
        body: JSON.stringify({
          application_id: applicationId || null,
          interview_type: interviewType,
          mode,
          total_questions: totalQuestions,
          days_until_interview: daysUntil,
        }),
      });
      router.push(`/interviews/${created.session.id}`);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "面试场次创建失败，请重试");
    } finally {
      setStarting(false);
    }
  }

  return (
    <div className="interview-setup-page">
      <header className="interview-page-heading">
        <div>
          <span className="interview-eyebrow"><Sparkles size={13} /> INTERVIEW STUDIO</span>
          <h1>把下一场面试，练成一次可复盘的进步</h1>
          <p>按你的岗位、准备时间和长期记忆生成一份确定性练习蓝图。</p>
        </div>
        {overview && (
          <div className="interview-memory-pill" aria-label="长期记忆概览">
            <span>{overview.memory_summary.assessed_topics} 个已评估考点</span>
            <b>{overview.memory_summary.gap_topics + overview.memory_summary.at_risk_topics}</b>
            <span>个优先补强</span>
          </div>
        )}
      </header>

      {error && <div className="interview-inline-error" role="alert">{error}</div>}

      <div className="interview-setup-grid">
        <section className="interview-setup-card">
          <div className="interview-card-heading">
            <div><span className="interview-step">01</span><div><h2>配置练习</h2><p>蓝图会结合记忆缺口与目标岗位动态排题</p></div></div>
            <CircleHelp aria-hidden="true" size={17} />
          </div>

          <label className="interview-field">
            <span>关联投递</span>
            <select aria-label="关联投递" onChange={(event) => setApplicationId(event.target.value)} value={applicationId}>
              <option value="">仅练习通用考点</option>
              {applications.map((application) => (
                <option key={application.id} value={application.id}>
                  {application.company} · {application.title}
                </option>
              ))}
            </select>
          </label>

          <div className="interview-fields-row">
            <label className="interview-field">
              <span>面试类型</span>
              <select aria-label="面试类型" onChange={(event) => setInterviewType(event.target.value as InterviewType)} value={interviewType}>
                {interviewTypes.map((type) => <option key={type} value={type}>{interviewTypeLabel(type)}</option>)}
              </select>
            </label>
            <label className="interview-field">
              <span>练习题数</span>
              <select aria-label="练习题数" onChange={(event) => setTotalQuestions(Number(event.target.value))} value={totalQuestions}>
                {[4, 6, 8, 10, 12].map((count) => <option key={count} value={count}>{count} 道</option>)}
              </select>
            </label>
          </div>

          <label className="interview-field">
            <span>距离面试天数</span>
            <div className="interview-days-control">
              <CalendarClock aria-hidden="true" size={17} />
              <input
                aria-label="距离面试天数"
                max="3650"
                min="0"
                onChange={(event) => setDaysInput(event.target.value)}
                placeholder="暂未确定"
                type="number"
                value={daysInput}
              />
              <span>天</span>
            </div>
          </label>

          <div className="interview-mode-selector" role="group" aria-label="回答方式">
            <button aria-pressed={mode === "text"} onClick={() => setMode("text")} type="button">
              <span className="interview-mode-icon">Aa</span><span><b>文字回答</b><small>按自己的节奏组织答案</small></span>
            </button>
            <button aria-pressed={mode === "voice"} onClick={() => setMode("voice")} type="button">
              <span className="interview-mode-icon"><Mic2 size={17} /></span><span><b>语音模拟</b><small>练习临场表达与节奏</small></span>
            </button>
          </div>

          <button className="interview-primary-button" disabled={loading || starting} onClick={() => void startSession()} type="button">
            <Play size={16} fill="currentColor" />{starting ? "正在生成蓝图…" : "开始模拟面试"}<ArrowRight size={16} />
          </button>
          <p className="interview-privacy-note">每题最多两轮追问 · 结束后生成复盘与长期记忆证据</p>
        </section>

        <aside className="interview-strategy-column">
          <section className={`interview-strategy-card mode-${strategy.mode}`} aria-live="polite">
            <div className="interview-strategy-top"><span className="interview-strategy-icon"><Timer size={17} /></span><span>{strategy.mode === "sprint" ? "SPRINT MODE" : "PREP STRATEGY"}</span><span className="interview-strategy-days">{daysUntil ?? "—"}<small>天</small></span></div>
            <h2>{strategy.mode === "sprint" ? "临考冲刺模式已开启" : strategy.mode === "balanced" ? "稳步收敛，优先补足短板" : "探索与巩固并行"}</h2>
            <p>{strategy.mode === "sprint" ? "减少新知识探索，集中练习高优先级缺口与岗位必备考点。" : "根据准备时间平衡长期记忆、岗位要求与基础考点。"}</p>
            <div className="interview-strategy-meter"><span style={{ width: `${Math.max(10, Math.round((1 - strategy.exploration) * 100))}%` }} /></div>
            <div className="interview-strategy-legend"><span>重点加权 {strategy.target_weight.toFixed(1)}×</span><strong>探索 {Math.round(strategy.exploration * 100)}%</strong><span>{strategy.mode === "sprint" ? "临考收敛" : "平衡演练"}</span></div>
          </section>

          {overview?.continue_session && (
            <button className="interview-continue-card" onClick={() => router.push(`/interviews/${overview.continue_session?.id}`)} type="button" aria-label="继续进行中的面试">
              <span className="interview-continue-icon"><Play size={16} fill="currentColor" /></span>
              <span><small>上次练习尚未结束</small><b>继续进行中的面试</b></span>
              <ArrowRight size={17} />
            </button>
          )}

          {overview?.recommended_topic && (
            <div className="interview-recommended-card"><span>建议优先复测</span><strong>{overview.recommended_topic.label ?? overview.recommended_topic.topic_key}</strong><small>来自你的长期记忆与近期练习</small></div>
          )}
        </aside>
      </div>

      <section className="interview-history-section">
        <div className="interview-section-heading"><div><span className="interview-eyebrow">YOUR PRACTICE LOG</span><h2>最近一次面试</h2></div><span>{overview?.sessions.length ?? 0} 场记录</span></div>
        {loading ? <p className="interview-empty-state" role="status">正在载入面试记录…</p> : overview?.sessions.length ? (
          <div className="interview-history-list">
            {overview.sessions.slice(0, 5).map((session) => (
              <button className="interview-history-item" key={session.id} onClick={() => router.push(session.status === "completed" ? `/interviews/${session.id}/report` : `/interviews/${session.id}`)} type="button">
                <span className="interview-history-mark"><Mic2 size={16} /></span>
                <span className="interview-history-copy"><b>{interviewTypeLabel(session.interview_type)}</b><small>{formatSessionDate(session.created_at)}</small></span>
                <span className="interview-history-score">{session.total_score ?? "—"}<small>分</small></span>
                <ArrowRight aria-hidden="true" size={16} />
              </button>
            ))}
          </div>
        ) : <p className="interview-empty-state">完成第一场练习后，复盘记录会出现在这里。</p>}
      </section>
    </div>
  );
}
