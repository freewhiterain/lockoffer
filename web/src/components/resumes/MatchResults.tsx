import React from "react";
import { LocateFixed } from "lucide-react";
import { topicLabel } from "@/lib/format";
import { fieldPath, readField } from "./resumeValidation";
import type { Analysis, Evidence, Gap } from "./resumeMatch";
import type { DocumentRecord } from "./templates";
import css from "./editor.module.css";

type Props = {
  analysis: Analysis;
  draft: DocumentRecord;
  locate: (path: string) => void;
  showReview: () => void;
  prepared: number[];
  prepare: (gap: Gap, index: number) => void;
};

export function MatchResults({ analysis, draft, locate, showReview, prepared, prepare }: Props) {
  const { matched, needs_clarification: clarify, unresolved = [], real_gaps: gaps } = analysis;
  const canReview = clarify.some((item) =>
    item.suggested_rewrite?.trim() &&
    draft.pending_suggestions?.some((s) => s.id === item.suggestion_id),
  );

  function source({ section_label: label, section_path: path }: Evidence) {
    if (!path || readField(draft.content_json, fieldPath(path)) === undefined) {
      return label && <p className="muted">{label}</p>;
    }
    return (
      <button
        type="button"
        className={css.evidenceLink}
        aria-label={label ? "定位原文 " + label : "定位原文"}
        onClick={() => locate(path)}
      >
        <LocateFixed size={15} aria-hidden />
        {label || "定位原文"}
      </button>
    );
  }

  return (
    <section aria-label="岗位对照结果" className={"stack " + css.match}>
      <p role="status">{analysis.summary_note}</p>
      {matched.length > 0 && (
        <section className={"stack " + css.result}>
          <h3>已有证据 · {matched.length}</h3>
          {matched.map((item, index) => (
            <article key={index}>
              <strong>{item.jd_requirement}</strong>
              <blockquote>{item.resume_evidence}</blockquote>
              {source(item)}
            </article>
          ))}
        </section>
      )}
      {clarify.length > 0 && (
        <section className={"stack " + css.result}>
          <h3>有待说明 · {clarify.length}</h3>
          {clarify.map((item, index) => (
            <article key={index}>
              <strong>{item.jd_requirement}</strong>
              <blockquote>{item.current_resume_text}</blockquote>
              {source(item)}
              <p>{item.reason}</p>
            </article>
          ))}
          {canReview && (
            <button className="button secondary" onClick={showReview}>
              查看改写建议
            </button>
          )}
        </section>
      )}
      {unresolved.length > 0 && (
        <section className={"stack " + css.result}>
          <h3>待核对 · {unresolved.length}</h3>
          <p className="muted">这些要求暂时无法判断，请核对岗位描述与简历原文。</p>
          {unresolved.map((item, index) => (
            <article key={index}>
              <strong>{item.jd_requirement}</strong>
              <p>{item.reason}</p>
            </article>
          ))}
        </section>
      )}
      {gaps.length > 0 && (
        <section className={"stack " + css.result}>
          <h3>需要补足 · {gaps.length}</h3>
          <p className="muted">简历中缺少对应证据，可以补充真实经历或准备面试案例。</p>
          {gaps.map((gap, index) => (
            <article key={index}>
              <strong>{gap.jd_requirement}</strong>
              <p>{gap.advice}</p>
              {gap.topic_key && (
                <div className="between">
                  <span className="muted">{topicLabel(gap.topic_key)}</span>
                  <button
                    className="button secondary"
                    disabled={prepared.includes(index)}
                    onClick={() => prepare(gap, index)}
                  >
                    {prepared.includes(index) ? "已加入准备清单" : "加入准备清单"}
                  </button>
                </div>
              )}
            </article>
          ))}
        </section>
      )}
    </section>
  );
}
