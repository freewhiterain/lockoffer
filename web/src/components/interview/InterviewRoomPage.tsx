"use client";

import { ArrowLeft, Check, Mic2, SkipForward, Sparkles, Timer, Volume2 } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import InterviewRetryCompare from "@/components/interview/InterviewRetryCompare";
import {
  interviewTypeLabel,
  submitInterviewAnswer,
  type InterviewRetryComparison,
  type InterviewSessionPayload,
  type InterviewTurn,
} from "@/lib/interviews";

function elapsedLabel(seconds: number): string {
  const minutes = Math.floor(seconds / 60).toString().padStart(2, "0");
  const remainder = (seconds % 60).toString().padStart(2, "0");
  return `${minutes}:${remainder}`;
}

function currentPrompt(turn: InterviewTurn): string {
  const pendingFollowup = [...turn.followups].reverse().find((item) => !item.answer);
  return pendingFollowup?.question ?? turn.question_text;
}

function topicLabel(topicKey: string): string {
  const key = topicKey.split(".").at(-1) ?? topicKey;
  const labels: Record<string, string> = {
    tradeoff: "方案权衡",
    conflict: "冲突处理",
    leadership: "团队协作",
    ownership: "责任担当",
    failure: "复盘与改进",
    ambiguity: "模糊问题分析",
    communication: "沟通表达",
    system_design: "系统设计",
    algorithms: "算法与数据结构",
    fundamentals: "基础知识",
    project: "项目经历",
    behavioral: "行为面试",
  };
  return labels[key] ?? key.replaceAll("_", " ").replace(/^./, (letter) => letter.toLocaleUpperCase());
}

export default function InterviewRoomPage() {
  const params = useParams<{ sessionId: string }>();
  const sessionId = params.sessionId;
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [payload, setPayload] = useState<InterviewSessionPayload | null>(null);
  const [answer, setAnswer] = useState("");
  const [elapsed, setElapsed] = useState(0);
  const [voiceMode, setVoiceMode] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [retryTurnId, setRetryTurnId] = useState<string | null>(null);
  const [retryQuestion, setRetryQuestion] = useState("");
  const [retryAnswer, setRetryAnswer] = useState("");
  const [retryComparisons, setRetryComparisons] = useState<Record<string, InterviewRetryComparison>>({});

  const loadSession = useCallback(async (accessToken: string) => {
    const loaded = await apiRequest<InterviewSessionPayload>(
      `/interviews/sessions/${sessionId}`,
      { accessToken },
    );
    setPayload(loaded);
    setVoiceMode(loaded.session.blueprint?.mode === "voice");
    return loaded;
  }, [sessionId]);

  useEffect(() => {
    let cancelled = false;
    const saved = loadAuthSession();
    if (!saved) {
      router.replace("/login");
      return () => { cancelled = true; };
    }
    setToken(saved.access_token);
    void apiRequest<InterviewSessionPayload>(`/interviews/sessions/${sessionId}`, {
      accessToken: saved.access_token,
    })
      .then((loaded) => {
        if (!cancelled) {
          setPayload(loaded);
          setVoiceMode(loaded.session.blueprint?.mode === "voice");
        }
      })
      .catch((cause: unknown) => {
        if (!cancelled) setError(cause instanceof ApiError ? cause.message : "面试场次载入失败");
      });
    return () => { cancelled = true; };
  }, [router, sessionId]);

  useEffect(() => {
    if (!payload || payload.session.status !== "active") return;
    const timer = window.setInterval(() => setElapsed((current) => current + 1), 1000);
    return () => window.clearInterval(timer);
  }, [payload?.session.status]);

  const activeTurn = useMemo(
    () => payload?.turns.find((turn) => turn.id === payload.current_turn_id) ?? null,
    [payload],
  );
  const completedCount = payload?.turns.filter((turn) => turn.status === "completed").length ?? 0;
  const prompt = activeTurn ? currentPrompt(activeTurn) : "本场题目已完成，可以生成复盘报告。";

  useEffect(() => { setAnswer(""); }, [activeTurn?.id, activeTurn?.followups.length]);
  useEffect(() => () => window.speechSynthesis?.cancel(), []);

  async function submitAnswer() {
    if (!token || !activeTurn || !answer.trim() || busy) return;
    setBusy(true);
    setError(null);
    try {
      await submitInterviewAnswer(sessionId, activeTurn.id, answer.trim(), token);
      setAnswer("");
      await loadSession(token);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "回答提交失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  async function skipTurn() {
    if (!token || !activeTurn || busy) return;
    setBusy(true);
    setError(null);
    try {
      await apiRequest(`/interviews/sessions/${sessionId}/turns/${activeTurn.id}/skip`, {
        method: "POST",
        accessToken: token,
      });
      await loadSession(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "跳过失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  }

  async function finishSession() {
    if (!token || busy || payload?.session.status === "completed") return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<{ report: Record<string, unknown> }>(
        `/interviews/sessions/${sessionId}/finish`,
        { method: "POST", accessToken: token },
      );
      setPayload((current) => current ? {
        ...current,
        session: {
          ...current.session,
          status: "completed",
          total_score: Number(result.report.total_score ?? 0),
          verdict: String(result.report.verdict ?? "needs_focus"),
          report: result.report,
        },
        current_turn_id: null,
        turns: current.turns.map((turn) => turn.status === "active"
          ? { ...turn, score: 0, status: "completed" }
          : turn),
      } : current);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "复盘报告生成失败");
    } finally {
      setBusy(false);
    }
  }

  async function startRetry(turn: InterviewTurn) {
    if (!token || busy) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<{ retry_question_text: string }>(
        `/interviews/turns/${turn.id}/retry/start`,
        { method: "POST", accessToken: token },
      );
      setRetryTurnId(turn.id);
      setRetryQuestion(result.retry_question_text);
      setRetryAnswer("");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "二刷题目生成失败");
    } finally {
      setBusy(false);
    }
  }

  async function submitRetry(turn: InterviewTurn) {
    if (!token || busy || !retryAnswer.trim()) return;
    setBusy(true);
    setError(null);
    try {
      const result = await apiRequest<{ comparison: InterviewRetryComparison }>(
        `/interviews/turns/${turn.id}/retry/submit`,
        {
          method: "POST",
          accessToken: token,
          body: JSON.stringify({ answer_text: retryAnswer.trim() }),
        },
      );
      setRetryComparisons((current) => ({ ...current, [turn.id]: result.comparison }));
      setRetryTurnId(null);
      setRetryAnswer("");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "二刷回答提交失败");
    } finally {
      setBusy(false);
    }
  }

  function speakQuestion() {
    if (!window.speechSynthesis || typeof SpeechSynthesisUtterance === "undefined") return;
    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(prompt);
    utterance.lang = "zh-CN";
    window.speechSynthesis.speak(utterance);
  }

  if (!payload && !error) return <div className="interview-room-loading" role="status">正在准备面试间…</div>;
  if (!payload) return <div className="interview-inline-error" role="alert">{error}</div>;

  const report = payload.session.report;
  const finished = payload.session.status === "completed";

  return (
    <div className="interview-room" role="region" aria-label="沉浸模拟面试间">
      <header className="interview-room-topbar">
        <button className="interview-room-back" onClick={() => router.push("/interviews")} type="button"><ArrowLeft size={16} />退出面试间</button>
        <div className="interview-room-brand"><span><Sparkles size={13} /></span> LOCKOFFER <b>INTERVIEW</b></div>
        <div className="interview-room-session-meta"><span>{interviewTypeLabel(payload.session.interview_type)}</span><span className="interview-room-divider" /><span>{voiceMode ? "语音模拟" : "文字练习"}</span></div>
      </header>

      {error && <div className="interview-room-error" role="alert">{error}</div>}

      <div className="interview-room-layout">
        <aside className="interview-room-progress" aria-label="题目进度">
          <div className="interview-room-progress-label"><span>答题进度</span><b>{String(completedCount).padStart(2, "0")}<i> / {String(payload.turns.length).padStart(2, "0")}</i></b></div>
          <div className="interview-room-progress-line"><span style={{ height: `${payload.turns.length ? completedCount / payload.turns.length * 100 : 0}%` }} /></div>
          <div className="interview-room-turn-list">
            {payload.turns.map((turn) => (
              <div className={turn.id === activeTurn?.id ? "interview-room-turn is-current" : turn.status === "completed" ? "interview-room-turn is-done" : "interview-room-turn"} key={turn.id}>
                <span>{turn.status === "completed" ? <Check size={13} /> : String(turn.turn_index).padStart(2, "0")}</span>
                <small>{topicLabel(turn.topic_key)}</small>
              </div>
            ))}
          </div>
          <div className="interview-room-clock"><Timer size={15} /><span>{elapsedLabel(elapsed)}</span></div>
        </aside>

        <section className="interview-room-main">
          <div className="interview-room-question-meta">
            <span>{activeTurn ? `第 ${String(activeTurn.turn_index).padStart(2, "0")} 题 / 共 ${String(payload.turns.length).padStart(2, "0")} 题` : "本场练习已完成"}</span>
            {activeTurn && <span>难度 L{activeTurn.difficulty_level} · {topicLabel(activeTurn.topic_key)}</span>}
          </div>
          <h1 aria-live="polite">{prompt}</h1>
          {activeTurn && <p className="interview-room-question-note">先讲清背景与判断，再说明关键行动和验证结果。</p>}

          {!finished && activeTurn && (
            <div className="interview-room-answer-card">
              <div className="interview-room-answer-heading"><span>你的回答</span><span>{answer.trim().length} 字</span></div>
              <textarea
                aria-label="你的回答"
                maxLength={10000}
                onChange={(event) => setAnswer(event.target.value)}
                placeholder="像真实面试一样组织你的回答，可以从背景、行动、结果开始…"
                value={answer}
              />
              <div className="interview-room-answer-footer"><span>回答会用于本场复盘与个人记忆更新</span><span>⌘ ↵ 提交</span></div>
            </div>
          )}

          {finished && report && (
            <section className="interview-room-report" aria-label="本场复盘报告">
              <div className="interview-room-report-cta-bar">
                <button
                  className="button button-primary"
                  onClick={() => router.push(`/interviews/${sessionId}/report`)}
                  type="button"
                >
                  查看完整多维复盘报告与图表 →
                </button>
              </div>
              <div className="interview-room-report-score"><strong>{String(report.total_score ?? payload.session.total_score ?? 0)}</strong><span>本场得分</span></div>
              <div><span className="interview-room-report-kicker">练习完成</span><h2>{String(report.summary ?? "本场练习已完成，复盘结果已保存。")}</h2><p>低分考点可以一题二刷，系统会保留初答与重答的差异。</p></div>
            </section>
          )}

          {finished && payload.turns.some((turn) => turn.answer_text && turn.score !== null && turn.score < 75) && (
            <section className="interview-room-retry-list" aria-label="复测薄弱考点">
              <div className="interview-room-retry-heading"><span>二次练习</span><h2>把薄弱题再答一遍</h2><p>保留初答分数，对照你补充的证据与表达。</p></div>
              {payload.turns.filter((turn) => turn.answer_text && turn.score !== null && turn.score < 75).map((turn) => {
                const localComparison = retryComparisons[turn.id];
                const evaluation = turn.evaluation ?? {};
                const savedRetryEvaluation = evaluation.retry_evaluation;
                const savedComparison = turn.retry_score !== null && turn.retry_answer_text
                  ? {
                    turn_id: turn.id,
                    topic_key: turn.topic_key,
                    initial_score: turn.score ?? 0,
                    retry_score: turn.retry_score,
                    delta: turn.retry_score - (turn.score ?? 0),
                    initial_answer: turn.answer_text,
                    retry_answer: turn.retry_answer_text,
                    diff_summary: turn.retry_diff_summary ?? "二刷结果已保存。",
                    initial_evaluation: Object.fromEntries(Object.entries(evaluation).filter(([key]) => !["retry_evaluation", "retry_score_delta"].includes(key))),
                    retry_evaluation: savedRetryEvaluation && typeof savedRetryEvaluation === "object" ? savedRetryEvaluation as Record<string, unknown> : {},
                  } satisfies InterviewRetryComparison
                  : null;
                const comparison = localComparison ?? savedComparison;
                return (
                  <article className="interview-room-retry-card" key={turn.id}>
                    <div className="interview-room-retry-card-title"><strong>{topicLabel(turn.topic_key)}</strong><span>初答 {turn.score} 分</span></div>
                    {comparison ? <InterviewRetryCompare comparison={comparison} /> : retryTurnId === turn.id ? (
                      <div className="interview-room-retry-editor">
                        <p>{retryQuestion || turn.retry_question_text}</p>
                        <textarea aria-label={`二刷回答 ${turn.topic_key}`} onChange={(event) => setRetryAnswer(event.target.value)} placeholder="用新的场景与验证结果重新组织回答…" value={retryAnswer} />
                        <button className="interview-room-submit" disabled={busy || !retryAnswer.trim()} onClick={() => void submitRetry(turn)} type="button">{busy ? "正在保存…" : "提交二刷回答"}</button>
                      </div>
                    ) : (
                      <button className="interview-room-retry-start" disabled={busy} onClick={() => void startRetry(turn)} type="button">开始二刷：{turn.topic_key}</button>
                    )}
                  </article>
                );
              })}
            </section>
          )}

          <div className="interview-room-controls">
            {!finished && activeTurn ? (
              <>
                <button className="interview-room-secondary" onClick={speakQuestion} type="button"><Volume2 size={15} />朗读当前问题</button>
                <button className="interview-room-secondary" disabled={busy} onClick={() => void skipTurn()} type="button"><SkipForward size={15} />跳过本题</button>
                <button className="interview-room-submit" disabled={busy || !answer.trim()} onClick={() => void submitAnswer()} type="button"><Mic2 size={15} />{busy ? "正在保存…" : "提交回答"}</button>
              </>
            ) : !finished ? (
              <button className="interview-room-submit" disabled={busy} onClick={() => void finishSession()} type="button">结束并生成报告</button>
            ) : (
              <button className="interview-room-secondary" onClick={() => router.push("/interviews")} type="button">返回面试工作台</button>
            )}
            {!finished && activeTurn && <button className="interview-room-finish" disabled={busy} onClick={() => void finishSession()} type="button">结束并生成报告</button>}
          </div>
          {finished && payload.session.application_id && (
            <button className="interview-room-sprint-link" onClick={() => router.push(`/sprint/${payload.session.application_id}`)} type="button">为这次投递整理 48h 突击包 <ArrowLeft size={14} /></button>
          )}
        </section>
      </div>

      {voiceMode && <div className="interview-room-voice-status"><span className="interview-room-wave"><i /><i /><i /><i /><i /></span>语音剧场已就绪 · 可朗读题目，回答仍可使用文字输入</div>}
    </div>
  );
}
