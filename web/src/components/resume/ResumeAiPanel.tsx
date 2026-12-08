"use client";

import { AlertCircle, ArrowDownToLine, ArrowUpRight, Check, FileUp, Sparkles, X } from "lucide-react";
import React, { forwardRef, useCallback, useImperativeHandle, useState } from "react";

import type {
  JdClarificationItem,
  JdMatchResult,
  JdRealGapItem,
  ResumeAiReviewMode,
  ResumeAiReviewRequest,
  ResumeAiReviewResult,
  ResumeAiSuggestion,
  ResumeAiStyle,
} from "@/lib/resume-ai";
import type { ResumeRecord } from "@/lib/resume-schema";

export interface ResumeAiPanelHandle {
  startReview: (mode: ResumeAiReviewMode, sectionPath?: string, style?: ResumeAiStyle) => void;
}

type PanelTab = "review" | "jd" | "import";

interface ResumeAiPanelProps {
  initialSuggestions?: ResumeAiSuggestion[];
  onReview: (request: ResumeAiReviewRequest) => Promise<ResumeAiReviewResult>;
  onDecide: (suggestionId: string, action: "accept" | "reject", editedText?: string) => Promise<unknown>;
  onJdMatch: (rawJdText: string) => Promise<JdMatchResult>;
  onPrepareGap: (gap: JdRealGapItem) => Promise<void>;
  onImport: (file: File) => Promise<ResumeRecord>;
  onFocusPath?: (sectionPath: string) => void;
}

function getEvidenceLabel(source: Record<string, unknown>): string {
  if (source.type === "library") return `来源：资料库《${String(source.document_title ?? "项目资料")}》`;
  return "来源：简历原句";
}

function clarificationAsSuggestion(item: JdClarificationItem): ResumeAiSuggestion {
  return {
    id: item.suggestion_id,
    section_path: item.section_path,
    suggestion_type: "jd_match",
    original_text: item.current_resume_text,
    suggested_text: item.suggested_rewrite,
    reason: item.reason,
    evidence_source: { type: "resume", quote: item.evidence_quote },
    status: "pending",
  };
}

export const ResumeAiPanel = forwardRef<ResumeAiPanelHandle, ResumeAiPanelProps>(function ResumeAiPanel(
  { initialSuggestions = [], onReview, onDecide, onJdMatch, onPrepareGap, onImport, onFocusPath },
  ref,
) {
  const [tab, setTab] = useState<PanelTab>("review");
  const [reviewResult, setReviewResult] = useState<ResumeAiReviewResult | null>(() => initialSuggestions.length
    ? { summary_note: "以下建议尚待你逐条审阅。", suggestions: initialSuggestions }
    : null);
  const [jdResult, setJdResult] = useState<JdMatchResult | null>(null);
  const [jdText, setJdText] = useState("");
  const [instruction, setInstruction] = useState("");
  const [editedText, setEditedText] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const startReview = useCallback(async (mode: ResumeAiReviewMode, sectionPath?: string, style: ResumeAiStyle = "polish") => {
    setTab("review"); setBusy("review"); setError(""); setNotice("");
    try {
      const result = await onReview({ mode, section_path: sectionPath, instruction, style });
      setReviewResult(result);
      setEditedText(Object.fromEntries(result.suggestions.map((item) => [item.id, item.suggested_text ?? ""])));
      if (!result.suggestions.length) setNotice("没有找到同时具备精确原文依据的改写建议。");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "AI 诊断失败，请稍后重试"); }
    finally { setBusy(""); }
  }, [instruction, onReview]);

  useImperativeHandle(ref, () => ({ startReview: (mode, path, style) => { void startReview(mode, path, style); } }), [startReview]);

  const decide = async (suggestion: ResumeAiSuggestion, action: "accept" | "reject") => {
    setBusy(suggestion.id); setError(""); setNotice("");
    try {
      await onDecide(suggestion.id, action, action === "accept" ? (editedText[suggestion.id] ?? suggestion.suggested_text ?? "") : undefined);
      setReviewResult((current) => current ? { ...current, suggestions: current.suggestions.filter((item) => item.id !== suggestion.id) } : current);
      setJdResult((current) => current ? { ...current, needs_clarification: current.needs_clarification.filter((item) => item.suggestion_id !== suggestion.id) } : current);
      setNotice(action === "accept" ? "已采纳并保存，简历版本已更新。" : "已忽略这条建议。");
    } catch (cause) { setError(cause instanceof Error ? cause.message : "处理建议失败"); }
    finally { setBusy(""); }
  };

  async function matchJd() {
    setBusy("jd"); setError(""); setNotice("");
    try { setJdResult(await onJdMatch(jdText)); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "JD 对照失败"); }
    finally { setBusy(""); }
  }

  async function prepareGap(gap: JdRealGapItem) {
    setBusy(gap.topic_key); setError("");
    try { await onPrepareGap(gap); setNotice("已加入后续面试准备清单。权重为 0，不改变能力评分。"); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "加入准备清单失败"); }
    finally { setBusy(""); }
  }

  async function importFile(file?: File) {
    if (!file) return;
    setBusy("import"); setError(""); setNotice("");
    try { await onImport(file); setBusy(""); }
    catch (cause) { setError(cause instanceof Error ? cause.message : "简历导入失败"); setBusy(""); }
  }

  function focusPath(path: string) {
    onFocusPath?.(path);
    const target = Array.from(document.querySelectorAll<HTMLElement>("[data-resume-path]"))
      .find((element) => element.dataset.resumePath === path);
    target?.scrollIntoView({ behavior: "smooth", block: "center" });
  }

  const displaySuggestions = tab === "jd"
    ? (jdResult?.needs_clarification ?? []).map(clarificationAsSuggestion)
    : reviewResult?.suggestions ?? [];

  return (
    <div className="resume-ai-panel">
      <div className="resume-assistant-heading"><span><Sparkles size={15} /></span><div><p className="workspace-eyebrow">STUDIO ASSISTANT</p><h2>简历搭档</h2></div></div>
      <div aria-label="简历 AI 工具" className="resume-ai-tabs" role="tablist">
        <button aria-selected={tab === "review"} onClick={() => setTab("review")} role="tab" type="button">AI 诊断改写</button>
        <button aria-selected={tab === "jd"} onClick={() => setTab("jd")} role="tab" type="button">按 JD 定制</button>
        <button aria-selected={tab === "import"} onClick={() => setTab("import")} role="tab" type="button">导入简历</button>
      </div>
      {error && <div className="resume-ai-inline-error" role="alert"><AlertCircle size={13} />{error}</div>}
      {notice && <p className="resume-ai-notice" role="status">{notice}</p>}

      {tab === "review" && <section aria-label="AI 诊断改写" className="resume-ai-tab-panel" role="tabpanel">
        <div className="resume-ai-intro"><strong>只生成建议，采纳后才会改动简历</strong><p>每条建议都要通过原句引用校验。缺少指标时保留补充占位符，不会替你编造数字。</p></div>
        <label className="resume-field" htmlFor="resume-ai-instruction"><span>希望改进的方向（可选）</span><textarea id="resume-ai-instruction" onChange={(event) => setInstruction(event.target.value)} placeholder="例如：更突出我承担的架构设计工作" rows={2} value={instruction} /></label>
        <div className="resume-ai-action-row"><button className="button button-primary" disabled={Boolean(busy)} onClick={() => void startReview("one_issue")} type="button"><Sparkles size={13} />{busy === "review" ? "分析中…" : "帮我找 1 处最值得改的"}</button><button className="resume-ai-secondary" disabled={Boolean(busy)} onClick={() => void startReview("full_review")} type="button">完整诊断</button></div>
        {reviewResult && <p className="resume-ai-summary">{reviewResult.summary_note}</p>}
      </section>}

      {tab === "jd" && <section aria-label="按 JD 对照" className="resume-ai-tab-panel" role="tabpanel">
        <label className="resume-field" htmlFor="resume-jd-text"><span>粘贴目标岗位 JD</span><textarea id="resume-jd-text" maxLength={40000} onChange={(event) => setJdText(event.target.value)} placeholder="粘贴岗位职责与任职要求…" rows={6} value={jdText} /></label>
        <button className="button button-primary resume-ai-full-button" disabled={busy === "jd" || jdText.trim().length < 30} onClick={() => void matchJd()} type="button"><ArrowDownToLine size={13} />{busy === "jd" ? "对照中…" : "开始对照"}</button>
        {jdResult && <>
          <div aria-label="岗位要求对照统计" className="resume-jd-counts"><span className="count-matched">已满足 <strong>{jdResult.matched.length}</strong></span><span className="count-clarify">可补充 <strong>{jdResult.needs_clarification.length}</strong></span><span className="count-gap">真实缺口 <strong>{jdResult.real_gaps.length}</strong></span></div>
          <p className="resume-jd-disclaimer">{jdResult.summary_note}</p>
          {jdResult.matched.map((item, index) => <button className="resume-jd-result-row is-matched" key={`${item.section_path}-${index}`} onClick={() => focusPath(item.section_path)} type="button"><Check size={13} /><span><strong>{item.jd_requirement}</strong><small>依据：{item.resume_evidence}</small></span></button>)}
          {jdResult.real_gaps.map((gap) => <article className="resume-jd-gap-card" key={`${gap.topic_key}-${gap.jd_requirement}`}><strong>{gap.jd_requirement}</strong><p>{gap.advice}</p><button disabled={busy === gap.topic_key} onClick={() => void prepareGap(gap)} type="button">{busy === gap.topic_key ? "正在加入…" : "记入后续面试准备"}<ArrowUpRight size={12} /></button></article>)}
        </>}
      </section>}

      {tab === "import" && <section aria-label="导入简历文件" className="resume-ai-tab-panel resume-import-panel" role="tabpanel">
        <span className="resume-import-icon"><FileUp size={20} /></span><strong>把现有简历整理成可编辑内容</strong><p>支持文字版 PDF、DOCX、Markdown 和 TXT，文件不超过 10MB。扫描图片版 PDF 暂不支持。</p>
        <label className="button button-primary resume-import-button">{busy === "import" ? "正在解析…" : "选择简历文件"}<input accept=".pdf,.docx,.md,.txt,application/pdf" disabled={busy === "import"} onChange={(event) => void importFile(event.currentTarget.files?.[0])} type="file" /></label>
      </section>}

      {displaySuggestions.length > 0 && <div aria-label="待审阅建议" className="resume-ai-suggestion-list">{displaySuggestions.map((suggestion) => <article className="resume-diff-card" key={suggestion.id}>
        <div className="resume-diff-card-heading"><span className="resume-suggestion-type">{suggestion.suggestion_type === "metric_missing" ? "补充可验证指标" : suggestion.suggestion_type === "jd_match" ? "表达可补充" : "改写建议"}</span><button aria-label="关闭建议" onClick={() => void decide(suggestion, "reject")} type="button"><X size={13} /></button></div>
        <div className="resume-diff-before"><small>原句</small><del>{suggestion.original_text}</del></div>
        <label className="resume-diff-after"><small>建议改写 · 可直接微调</small><textarea aria-label={`建议改写 ${suggestion.section_path}`} onChange={(event) => setEditedText((current) => ({ ...current, [suggestion.id]: event.target.value }))} rows={4} value={editedText[suggestion.id] ?? suggestion.suggested_text ?? ""} /></label>
        <p className="resume-diff-reason">{suggestion.reason}</p><span className="resume-evidence-badge">{getEvidenceLabel(suggestion.evidence_source)}</span>
        <button className="resume-show-source" onClick={() => focusPath(suggestion.section_path)} type="button">定位原句</button>
        <div className="resume-diff-actions"><button className="resume-diff-accept" disabled={busy === suggestion.id} onClick={() => void decide(suggestion, "accept")} type="button"><Check size={13} />采纳写入</button><button className="resume-diff-reject" disabled={busy === suggestion.id} onClick={() => void decide(suggestion, "reject")} type="button">忽略</button></div>
      </article>)}</div>}
    </div>
  );
});
