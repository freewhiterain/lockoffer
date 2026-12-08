"use client";

import Link from "next/link";
import { ArrowUpRight, Clock3, FileText, MessageSquareQuote, X } from "lucide-react";
import React, { useEffect } from "react";

import type { KnowledgeNodeDetail } from "@/lib/dashboard";

const statusLabels: Record<string, string> = {
  mastered: "熟练",
  proficient: "掌握",
  at_risk: "待加强",
  gap: "高频缺口",
  unassessed: "待评估",
};

function formatDate(value: string | null): string {
  if (!value) return "尚无评估记录";
  return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric" }).format(
    new Date(value),
  );
}

function ScoreHistory({ scores }: { scores: KnowledgeNodeDetail["score_history"] }) {
  if (!scores.length) {
    return <p className="drawer-empty-note">积累更多面试证据后，这里会出现能力变化。</p>;
  }
  const values = scores.map((entry) => Math.max(0, Math.min(1, entry.score)));
  const points = values
    .map((value, index) => {
      const x = values.length === 1 ? 50 : 8 + (index / (values.length - 1)) * 84;
      const y = 66 - value * 48;
      return `${x},${y}`;
    })
    .join(" ");
  return (
    <div className="drawer-score-chart" aria-label="能力分数历史">
      <svg viewBox="0 0 100 74" role="img" aria-label="分数变化折线图">
        <line x1="6" y1="66" x2="94" y2="66" />
        <line x1="6" y1="42" x2="94" y2="42" />
        <line x1="6" y1="18" x2="94" y2="18" />
        <polyline points={points} />
        {values.map((value, index) => {
          const x = values.length === 1 ? 50 : 8 + (index / (values.length - 1)) * 84;
          const y = 66 - value * 48;
          return <circle cx={x} cy={y} key={`${x}-${y}`} r="2.3" />;
        })}
      </svg>
      <div className="drawer-chart-labels">
        <span>{formatDate(scores[0].observed_at)}</span>
        {scores.length > 1 && <span>{formatDate(scores[scores.length - 1].observed_at)}</span>}
      </div>
    </div>
  );
}

export interface NodeInspectorDrawerProps {
  detail: KnowledgeNodeDetail | null;
  onClose: () => void;
}

export function NodeInspectorDrawer({ detail, onClose }: NodeInspectorDrawerProps) {
  useEffect(() => {
    if (!detail) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [detail, onClose]);

  if (!detail) return null;
  const state = detail.state;
  return (
    <div className="drawer-backdrop" onClick={onClose}>
      <aside
        aria-label={`${state.topic_label}能力详情`}
        aria-modal="true"
        className="node-inspector-drawer"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
      >
        <div className="drawer-header">
          <div>
            <p className="workspace-eyebrow">NODE INSPECTOR</p>
            <h2>{state.topic_label}</h2>
          </div>
          <button aria-label="关闭考点详情" className="drawer-close" onClick={onClose} type="button"><X size={17} /></button>
        </div>
        <div className="drawer-status-block">
          <div className="drawer-score"><strong>{state.mastery_score}</strong><span>/ 100</span></div>
          <span className={`knowledge-status-badge state-${state.status}`}><i />{statusLabels[state.status]}</span>
          <p>{state.domain_group} <span>·</span> 后验置信度 {Math.round(state.confidence * 100)}%</p>
          <div className="drawer-confidence-track"><span style={{ width: `${Math.round(state.confidence * 100)}%` }} /></div>
        </div>

        <section className="drawer-section">
          <div className="drawer-section-heading"><h3><MessageSquareQuote size={15} />来源原话</h3><span>{detail.recent_observations.length} 条</span></div>
          {detail.recent_observations.length ? (
            <ul className="evidence-quote-list">
              {detail.recent_observations.map((observation) => (
                <li key={observation.id}>
                  <blockquote>“{observation.quote}”</blockquote>
                  <div><span>{({ real_interview: "真实面试", mock_interview: "模拟面试", resume_claim: "简历自述", self_check: "面后自评", jd_target: "目标 JD" } as Record<string, string>)[observation.source_type] ?? observation.source_type}</span><span>可靠度 {Math.round(observation.reliability * 100)}%</span><time>{formatDate(observation.observed_at)}</time></div>
                </li>
              ))}
            </ul>
          ) : <p className="drawer-empty-note">还没有可展示的面试原话。</p>}
        </section>

        <section className="drawer-section">
          <div className="drawer-section-heading"><h3><Clock3 size={15} />分数变化</h3><span>{detail.score_history.length} 次记录</span></div>
          <ScoreHistory scores={detail.score_history} />
        </section>

        <section className="drawer-section">
          <div className="drawer-section-heading"><h3>待处理提示</h3><span>{detail.issues.length} 条</span></div>
          {detail.issues.length ? (
            <ul className="drawer-issue-list">
              {detail.issues.map((issue) => <li key={issue.issue_key}><span className={`issue-dot severity-${issue.severity}`} /><span>{issue.title}</span><ArrowUpRight size={13} /></li>)}
            </ul>
          ) : <p className="drawer-empty-note">当前没有待处理提示。</p>}
        </section>

        <section className="drawer-section drawer-resumes">
          <div className="drawer-section-heading"><h3><FileText size={15} />相关简历</h3><span>{detail.related_resumes.length} 份</span></div>
          {detail.related_resumes.map((resume) => <div className="related-resume-row" key={resume.id}><span>{resume.title}</span><small>V{resume.version}</small></div>)}
        </section>

        <div className="drawer-footer">
          <Link className="button button-primary drawer-practice-cta" href={`/interviews?focus=${encodeURIComponent(state.topic_key)}`}>
            立即针对该考点练 1 题 <ArrowUpRight size={15} />
          </Link>
          <p>最近评估：{formatDate(state.last_assessed_at)} · 下次复测：{formatDate(state.next_review_at)}</p>
        </div>
      </aside>
    </div>
  );
}
