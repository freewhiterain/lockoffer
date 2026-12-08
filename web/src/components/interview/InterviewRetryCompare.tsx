import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import React from "react";

import type { InterviewRetryComparison } from "@/lib/interviews";

function evaluationNotes(evaluation: Record<string, unknown>): string[] {
  const strengths = Array.isArray(evaluation.strengths)
    ? evaluation.strengths.filter((item): item is string => typeof item === "string")
    : [];
  const improvements = Array.isArray(evaluation.improvements)
    ? evaluation.improvements.filter((item): item is string => typeof item === "string")
    : [];
  return [...strengths, ...improvements].slice(0, 3);
}

function deltaLabel(delta: number): string {
  if (delta > 0) return `+${delta}`;
  if (delta < 0) return `−${Math.abs(delta)}`;
  return "±0";
}

export default function InterviewRetryCompare({
  comparison,
}: {
  comparison: InterviewRetryComparison;
}) {
  const improving = comparison.delta > 0;
  const declining = comparison.delta < 0;
  const DeltaIcon = improving ? ArrowUpRight : declining ? ArrowDownRight : Minus;
  const columns = [
    { label: "初答", answer: comparison.initial_answer, evaluation: comparison.initial_evaluation },
    { label: "重答", answer: comparison.retry_answer, evaluation: comparison.retry_evaluation },
  ];

  return (
    <section aria-label="一题二刷对比" className="interview-retry-compare">
      <header className="interview-retry-compare-header">
        <div><span>同一考点 · 换场景再验证</span><strong>{comparison.topic_key}</strong></div>
        <div aria-label={`分数变化 ${comparison.initial_score} 到 ${comparison.retry_score}`} className={`interview-retry-score${improving ? " is-up" : declining ? " is-down" : ""}`}>
          <DeltaIcon aria-hidden="true" size={14} />
          <strong>{`${comparison.initial_score} → ${comparison.retry_score} (${deltaLabel(comparison.delta)})`}</strong>
        </div>
      </header>
      <p className="interview-retry-summary">{comparison.diff_summary}</p>
      <div className="interview-retry-columns">
        {columns.map((column) => (
          <article aria-label={column.label} className="interview-retry-column" key={column.label}>
            <div className="interview-retry-column-heading"><span>{column.label}</span><span>{column.label === "初答" ? comparison.initial_score : comparison.retry_score} 分</span></div>
            <p className="interview-retry-answer">{column.answer || "未记录文字回答"}</p>
            {evaluationNotes(column.evaluation).length > 0 && (
              <ul>{evaluationNotes(column.evaluation).map((note, index) => <li key={`${index}-${note}`}>{note}</li>)}</ul>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}
