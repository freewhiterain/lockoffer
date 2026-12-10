"use client";

import { ArrowLeft, ArrowUpRight, BadgeCheck, Printer, ShieldAlert, Sparkles, Timer } from "lucide-react";
import { useParams, useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import type { SprintPackResponse } from "@/lib/interviews";

export default function SprintPackPage() {
  const params = useParams<{ applicationId: string }>();
  const applicationId = params.applicationId;
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [pack, setPack] = useState<SprintPackResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const saved = loadAuthSession();
    if (!saved) {
      router.replace("/login");
      setLoading(false);
      return () => { cancelled = true; };
    }
    setToken(saved.access_token);
    void apiRequest<SprintPackResponse>(`/sprint/${applicationId}`, { accessToken: saved.access_token })
      .then((result) => { if (!cancelled) setPack(result); })
      .catch((cause: unknown) => {
        if (!cancelled && !(cause instanceof ApiError && cause.status === 404)) {
          setError(cause instanceof ApiError ? cause.message : "突击包暂时无法载入");
        }
      })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [applicationId, router]);

  async function generatePack() {
    if (!token || generating) return;
    setGenerating(true);
    setError(null);
    try {
      const generated = await apiRequest<SprintPackResponse>(`/sprint/${applicationId}/generate`, {
        method: "POST",
        accessToken: token,
      });
      setPack(generated);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "突击包生成失败，请稍后重试");
    } finally {
      setGenerating(false);
    }
  }

  if (loading) return <div className="sprint-pack-loading" role="status">正在整理面试准备资料…</div>;

  if (!pack) {
    return (
      <div className="sprint-pack-empty">
        <span className="sprint-pack-empty-icon"><Sparkles size={20} /></span>
        <span className="interview-eyebrow">48 小时突击包</span>
        <h1>把临场准备，收束成一份清晰清单</h1>
        <p>结合岗位要求、薄弱考点与真实简历数据，一键生成冲刺清单。</p>
        {error && <p className="interview-inline-error" role="alert">{error}</p>}
        <button className="interview-primary-button" disabled={generating} onClick={() => void generatePack()} type="button">
          <Sparkles size={16} />{generating ? "正在整理…" : "生成我的 48h 突击包"}
        </button>
        <button className="sprint-pack-back" onClick={() => router.push("/board")} type="button"><ArrowLeft size={14} />返回投递看板</button>
      </div>
    );
  }

  const content = pack.content;
  const generatedLabel = new Intl.DateTimeFormat("zh-CN", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(content.generated_at));

  return (
    <div className="sprint-pack-page">
      <header className="sprint-pack-toolbar">
        <button className="sprint-pack-back" onClick={() => router.push("/board")} type="button"><ArrowLeft size={14} />投递看板</button>
        <div><span className="sprint-pack-live-dot" />已更新 · {generatedLabel}</div>
        <button className="sprint-pack-print" onClick={() => window.print()} type="button" aria-label="打印突击包"><Printer size={15} />打印突击包</button>
      </header>

      {error && <div className="interview-inline-error" role="alert">{error}</div>}

      <article className="sprint-pack-sheet">
        <section className="sprint-pack-hero">
          <div className="sprint-pack-hero-copy">
            <span className="interview-eyebrow"><Sparkles size={13} /> 48 小时冲刺</span>
            <h1>{content.company}<span> / </span>{content.job_title}</h1>
            <p>一份围绕当前考点与岗位要求整理的面试前行动清单。</p>
          </div>
          <div className="sprint-pack-countdown">
            <Timer size={16} />
            <strong>{content.hours_until_interview ?? "—"}</strong>
            <span>{content.hours_until_interview === null ? "准备窗口" : "小时后面试"}</span>
          </div>
        </section>

        <div className="sprint-pack-layout">
          <div className="sprint-pack-main-column">
            <section className="sprint-pack-section">
              <div className="sprint-pack-section-title"><span className="sprint-pack-step">1</span><div><h2>优先练习</h2><p>先回答最贴近岗位与近期薄弱项的题目</p></div></div>
              {content.top_questions.length ? content.top_questions.map((question, index) => (
                <article className="sprint-pack-question" key={`${question.topic_key}-${index}`}>
                  <div className="sprint-pack-question-meta"><span>第 {index + 1} 题</span><span>{question.topic_label}</span></div>
                  <h3>{question.question_text}</h3>
                  <ol>{question.answer_skeleton.map((step) => <li key={step}>{step}</li>)}</ol>
                </article>
              )) : <p className="sprint-pack-empty-note">暂时没有足够的题目来源；完成一次模拟面试后可重新生成。</p>}
            </section>

            <section className="sprint-pack-section sprint-pack-reverse-section">
              <div className="sprint-pack-section-title"><span className="sprint-pack-step">3</span><div><h2>留给面试官的问题</h2><p>结合团队目标、质量标准和协作方式追问</p></div></div>
              <ol className="sprint-pack-reverse-list">{content.reverse_questions.map((question, index) => <li key={question}><span className="sprint-pack-step">{index + 1}</span>{question}</li>)}</ol>
            </section>
          </div>

          <aside className="sprint-pack-side-column">
            <section className="sprint-pack-section sprint-pack-rescue-section">
              <div className="sprint-pack-section-title"><span className="sprint-pack-step">2</span><div><h2>短板急救卡</h2><p>每个考点只抓最有用的三步</p></div></div>
              {content.rescue_cards.length ? content.rescue_cards.map((card) => (
                <article className="sprint-pack-rescue-card" key={card.topic_key}>
                  <header><ShieldAlert size={14} /><strong>{card.topic_label}</strong><span>{card.status === "gap" ? "待补强" : "需复测"}</span></header>
                  <ul>{card.tips.map((tip) => <li key={tip}>{tip}</li>)}</ul>
                </article>
              )) : <p className="sprint-pack-empty-note">当前没有待补强考点。</p>}
            </section>

            <section className="sprint-pack-section sprint-pack-metrics-section">
              <div className="sprint-pack-section-title"><span>CV</span><div><h2>简历里的可核对指标</h2><p>只展示简历中已出现的数字</p></div></div>
              {content.resume_metrics.length ? (
                <div className="sprint-pack-metrics">{content.resume_metrics.map((metric) => <span key={metric}>{metric}<BadgeCheck size={13} /></span>)}</div>
              ) : <p className="sprint-pack-empty-note">简历中尚未提取到可核对的量化指标。</p>}
            </section>
          </aside>
        </div>

        <footer className="sprint-pack-footer"><span>LOCKOFFER · INTERVIEW STUDIO</span><span>基于当前岗位、练习记录与已保存简历整理</span><ArrowUpRight size={14} /></footer>
      </article>
    </div>
  );
}
