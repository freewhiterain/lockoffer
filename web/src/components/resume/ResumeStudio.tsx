"use client";

import { AlertCircle, ArrowDownToLine, Check, ChevronDown, Copy, History, RotateCcw, Sparkles, X } from "lucide-react";
import Link from "next/link";
import React, { useEffect, useMemo, useRef, useState } from "react";

import { ResumeContentEditor } from "@/components/resume/ResumeContentEditor";
import { ResumeAiPanel, type ResumeAiPanelHandle } from "@/components/resume/ResumeAiPanel";
import { RESUME_TEMPLATES, type ResumeTemplateProps } from "@/components/resume/templates";
import { apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import { RESUME_TEMPLATE_IDS, type ResumeRecord, type ResumeRevisionRecord, type ResumeSavePayload, type ResumeStyleConfig, type ResumeTemplateId } from "@/lib/resume-schema";
import type { JdMatchResult, JdRealGapItem, ResumeAiReviewRequest, ResumeAiReviewResult } from "@/lib/resume-ai";

interface ResumePitchResult {
  target_label: string;
  elevator_pitch_30s: string;
  interview_intro_2m: string;
  cover_letter: string;
  key_highlights: string[];
}

interface ResumeStudioProps {
  resume: ResumeRecord;
  revisions: ResumeRevisionRecord[];
  onSave: (payload: ResumeSavePayload) => Promise<ResumeRecord>;
  onRestore: (revisionId: string) => Promise<ResumeRecord>;
  onExport: () => Promise<void>;
  onReview: (request: ResumeAiReviewRequest) => Promise<ResumeAiReviewResult>;
  onDecide: (suggestionId: string, action: "accept" | "reject", editedText?: string) => Promise<ResumeRecord | null | void>;
  onJdMatch: (rawJdText: string) => Promise<JdMatchResult>;
  onPrepareGap: (gap: JdRealGapItem) => Promise<void>;
  onImport: (file: File) => Promise<ResumeRecord>;
}

type ResumeDraft = ResumeSavePayload;

const FALLBACK_STYLE_CONFIG: ResumeStyleConfig = {
  font_family: "noto-sans",
  font_size_pt: 10.0,
  line_height: 1.42,
  page_margin_mm: 14,
  accent_color: "#0F3D3E",
  smart_one_page: true,
};

function normalizeStyleConfig(raw: Partial<ResumeStyleConfig> | null | undefined): ResumeStyleConfig {
  return {
    font_family: raw?.font_family === "noto-serif" ? "noto-serif" : FALLBACK_STYLE_CONFIG.font_family,
    font_size_pt: typeof raw?.font_size_pt === "number" && Number.isFinite(raw.font_size_pt) ? raw.font_size_pt : FALLBACK_STYLE_CONFIG.font_size_pt,
    line_height: typeof raw?.line_height === "number" && Number.isFinite(raw.line_height) ? raw.line_height : FALLBACK_STYLE_CONFIG.line_height,
    page_margin_mm: typeof raw?.page_margin_mm === "number" && Number.isFinite(raw.page_margin_mm) ? raw.page_margin_mm : FALLBACK_STYLE_CONFIG.page_margin_mm,
    accent_color: typeof raw?.accent_color === "string" && raw.accent_color ? raw.accent_color : FALLBACK_STYLE_CONFIG.accent_color,
    smart_one_page: typeof raw?.smart_one_page === "boolean" ? raw.smart_one_page : FALLBACK_STYLE_CONFIG.smart_one_page,
  };
}

function toDraft(resume: ResumeRecord): ResumeDraft {
  return {
    title: resume.title,
    template_id: (RESUME_TEMPLATES[resume.template_id] ? resume.template_id : "atelier-clean") as ResumeTemplateId,
    target_job_id: resume.target_job_id,
    content_json: resume.content_json,
    style_config: normalizeStyleConfig(resume.style_config),
  };
}

function makeFingerprint(draft: ResumeDraft): string {
  return JSON.stringify(draft);
}

function formatRevisionDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "时间未知";
  return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}

export function ResumeStudio({ resume, revisions, onSave, onRestore, onExport, onReview, onDecide, onJdMatch, onPrepareGap, onImport }: ResumeStudioProps) {
  const [draft, setDraft] = useState<ResumeDraft>(() => toDraft(resume));
  const [version, setVersion] = useState(resume.version);
  const [saveState, setSaveState] = useState<"saved" | "dirty" | "saving" | "error">("saved");
  const [saveError, setSaveError] = useState("");
  const [templateMenuOpen, setTemplateMenuOpen] = useState(false);
  const [historyOpen, setHistoryOpen] = useState(false);
  const [restoreBusy, setRestoreBusy] = useState(false);
  const [exportBusy, setExportBusy] = useState(false);
  const [exportError, setExportError] = useState("");
  const [selectedBullet, setSelectedBullet] = useState<{ path: string; text: string } | null>(null);
  const [pages, setPages] = useState(1);
  const [pitchBusy, setPitchBusy] = useState(false);
  const [pitchResult, setPitchResult] = useState<ResumePitchResult | null>(null);
  const [pitchTab, setPitchTab] = useState<"30s" | "2m" | "letter">("30s");
  const [copiedPitch, setCopiedPitch] = useState(false);
  const assistantRef = useRef<ResumeAiPanelHandle>(null);
  const savedFingerprint = useRef(makeFingerprint(toDraft(resume)));
  const saveCallback = useRef(onSave);
  const fingerprint = useMemo(() => makeFingerprint(draft), [draft]);
  const template = RESUME_TEMPLATES[draft.template_id];
  const Template = template.component as React.ComponentType<ResumeTemplateProps>;

  useEffect(() => { saveCallback.current = onSave; }, [onSave]);

  useEffect(() => {
    if (fingerprint === savedFingerprint.current) return;
    setSaveState("dirty");
    const timer = window.setTimeout(async () => {
      setSaveState("saving");
      setSaveError("");
      try {
        const saved = await saveCallback.current(draft);
        savedFingerprint.current = fingerprint;
        setVersion(saved.version);
        setSaveState("saved");
      } catch (cause) {
        setSaveError(cause instanceof Error ? cause.message : "保存失败，请稍后重试");
        setSaveState("error");
      }
    }, 1500);
    return () => window.clearTimeout(timer);
  }, [draft, fingerprint]);

  useEffect(() => {
    const paper = document.getElementById("resume-paper");
    if (!paper) return;
    const updatePages = () => setPages(Math.max(1, Math.ceil(Math.max(0, paper.scrollHeight - 8) / 1123)));
    updatePages();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(updatePages);
    observer.observe(paper);
    return () => observer.disconnect();
  }, [draft, template]);

  function updateDraft(patch: Partial<ResumeDraft>) {
    setDraft((current) => ({ ...current, ...patch }));
  }

  async function restoreRevision(revisionId: string) {
    setRestoreBusy(true);
    try {
      const restored = await onRestore(revisionId);
      const nextDraft = toDraft(restored);
      setDraft(nextDraft);
      savedFingerprint.current = makeFingerprint(nextDraft);
      setVersion(restored.version);
      setSaveState("saved");
      setHistoryOpen(false);
    } catch (cause) {
      setSaveError(cause instanceof Error ? cause.message : "恢复版本失败");
      setSaveState("error");
    } finally {
      setRestoreBusy(false);
    }
  }

  async function exportPdf() {
    setExportBusy(true);
    setExportError("");
    try {
      await onExport();
    } catch (cause) {
      setExportError(cause instanceof Error ? cause.message : "PDF 导出失败，请稍后重试");
    } finally {
      setExportBusy(false);
    }
  }

  async function generatePitch() {
    if (pitchBusy) return;
    const session = loadAuthSession();
    if (!session) return;
    setPitchBusy(true);
    try {
      const result = await apiRequest<ResumePitchResult>(`/resumes/${resume.id}/pitch`, {
        method: "POST",
        accessToken: session.access_token,
        body: JSON.stringify({ job_id: draft.target_job_id ?? null, style: "technical" }),
      });
      setPitchResult(result);
    } finally {
      setPitchBusy(false);
    }
  }

  async function copyPitchText() {
    if (!pitchResult || typeof navigator === "undefined" || !navigator.clipboard) return;
    const text =
      pitchTab === "30s"
        ? pitchResult.elevator_pitch_30s
        : pitchTab === "2m"
          ? pitchResult.interview_intro_2m
          : pitchResult.cover_letter;
    await navigator.clipboard.writeText(text);
    setCopiedPitch(true);
    window.setTimeout(() => setCopiedPitch(false), 1800);
  }

  async function decideSuggestion(suggestionId: string, action: "accept" | "reject", editedText?: string) {
    const updated = await onDecide(suggestionId, action, editedText);
    if (!updated) return updated;
    const nextDraft = toDraft(updated);
    setDraft(nextDraft);
    savedFingerprint.current = makeFingerprint(nextDraft);
    setVersion(updated.version);
    setSaveState("saved");
    return updated;
  }

  const saveLabel = saveState === "saving"
    ? "保存中…"
    : saveState === "dirty"
      ? "等待自动保存…"
      : saveState === "error"
        ? "保存失败"
        : `已保存 · v${version}`;

  return (
    <div className="resume-studio-page">
      <header className="resume-studio-toolbar">
        <div className="resume-title-control">
          <label className="workspace-eyebrow" htmlFor="resume-title">简历名称</label>
          <input id="resume-title" onChange={(event) => updateDraft({ title: event.target.value })} value={draft.title} />
          <span className={`resume-save-state save-${saveState}`} role={saveState === "error" ? "alert" : "status"}>{saveLabel}</span>
        </div>
        <div className="resume-toolbar-actions">
          <div className="resume-template-picker">
            <button aria-expanded={templateMenuOpen} aria-label="切换简历模板" onClick={() => setTemplateMenuOpen((open) => !open)} type="button">
              <span>模板 · {template.name}</span><ChevronDown size={14} />
            </button>
            {templateMenuOpen && (
              <div aria-label="选择模板" className="resume-template-menu" role="listbox">
                {RESUME_TEMPLATE_IDS.map((id) => (
                  <button aria-selected={draft.template_id === id} key={id} onClick={() => {
                    updateDraft({ template_id: id });
                    setTemplateMenuOpen(false);
                  }} role="option" type="button">
                    <strong>{RESUME_TEMPLATES[id].name}</strong><span>{RESUME_TEMPLATES[id].direction}</span>
                  </button>
                ))}
              </div>
            )}
          </div>
          <label className="resume-smart-toggle"><input checked={draft.style_config.smart_one_page} onChange={(event) => updateDraft({ style_config: { ...draft.style_config, smart_one_page: event.target.checked } })} type="checkbox" />智能一页</label>
          <button className="resume-history-button" onClick={() => setHistoryOpen(true)} type="button"><History size={15} />版本历史</button>
          <button className="button button-primary resume-export-button" disabled={exportBusy} onClick={() => void exportPdf()} type="button">
            <ArrowDownToLine size={15} />{exportBusy ? "导出中…" : "导出 PDF"}
          </button>
        </div>
      </header>

      {(saveError || exportError) && <div className="resume-error-banner" role="alert"><AlertCircle size={15} />{saveError || exportError}</div>}

      <div className="resume-studio-layout">
        <aside aria-label="简历内容编辑" className="resume-edit-column">
          <ResumeContentEditor content={draft.content_json} onChange={(content_json) => updateDraft({ content_json })} />
        </aside>

        <section aria-label="简历实时预览" className="resume-preview-column">
          <div className="resume-preview-heading"><div><p className="workspace-eyebrow">LIVE PREVIEW</p><h2>A4 纸面预览</h2></div><span className="resume-page-count">当前 {pages} 页</span></div>
          <div className="resume-preview-viewport">
            <div className="resume-preview-paper">
              <Template content={draft.content_json} highlights={selectedBullet ? { [selectedBullet.path]: "changed" } : undefined} onSelectBullet={(path, text) => setSelectedBullet({ path, text })} paperId="resume-paper" style={draft.style_config} />
            </div>
            {pages > 1 && (
              <div className="resume-page-break-note" role="note">
                {draft.style_config.smart_one_page
                  ? `已开启智能一页（导出 PDF 时将自动压缩版式至一页），或精简约 ${Math.max(1, Math.ceil(pages * 2))} 行以获得更舒展排版。`
                  : `开启智能一页或精简约 ${Math.max(1, Math.ceil(pages * 2))} 行，即可压成一页。`}
              </div>
            )}
          </div>
          {selectedBullet && <div aria-label="所选经历快捷工具" className="resume-inline-tools" role="toolbar"><span>已选择一条经历</span><button onClick={() => assistantRef.current?.startReview("rewrite_bullet", selectedBullet.path)} type="button">AI 精修此条</button><button onClick={() => assistantRef.current?.startReview("rewrite_bullet", selectedBullet.path, "star")} type="button">STAR 重写</button><button onClick={() => assistantRef.current?.startReview("rewrite_bullet", selectedBullet.path, "concise")} type="button">精简表达</button></div>}
          <div className="resume-preview-meta"><span>Noto Sans SC · {draft.style_config.font_size_pt.toFixed(1)}pt · 行距 {draft.style_config.line_height.toFixed(2)}</span><span>210 × 297 mm</span></div>
        </section>

        <aside aria-label="简历准备助手" className="resume-assistant-column">
          <ResumeAiPanel initialSuggestions={resume.pending_suggestions?.map((item) => ({ ...item, status: "pending" as const }))} onDecide={decideSuggestion} onImport={onImport} onJdMatch={onJdMatch} onPrepareGap={onPrepareGap} onReview={onReview} ref={assistantRef} />
          <div className="resume-style-panel">
            <div className="resume-edit-section-heading"><div><p className="workspace-eyebrow">PAGE STYLE</p><h3>版式微调</h3></div></div>
            <label className="resume-field" htmlFor="resume-font-size"><span>正文字号</span><input id="resume-font-size" max="14" min="8.8" onChange={(event) => updateDraft({ style_config: { ...draft.style_config, font_size_pt: Number(event.target.value) } })} step="0.1" type="number" value={draft.style_config.font_size_pt} /></label>
            <label className="resume-field" htmlFor="resume-line-height"><span>行距</span><input id="resume-line-height" max="1.8" min="1.15" onChange={(event) => updateDraft({ style_config: { ...draft.style_config, line_height: Number(event.target.value) } })} step="0.01" type="number" value={draft.style_config.line_height} /></label>
            <label className="resume-field" htmlFor="resume-page-margin"><span>页边距</span><input id="resume-page-margin" max="24" min="8" onChange={(event) => updateDraft({ style_config: { ...draft.style_config, page_margin_mm: Number(event.target.value) } })} type="number" value={draft.style_config.page_margin_mm} /></label>
            <label className="resume-color-field" htmlFor="resume-accent"><span>主题色</span><input id="resume-accent" onChange={(event) => updateDraft({ style_config: { ...draft.style_config, accent_color: event.target.value } })} type="color" value={draft.style_config.accent_color} /></label>
            <label className="resume-field" htmlFor="resume-font-family"><span>字体风格</span><select id="resume-font-family" onChange={(event) => updateDraft({ style_config: { ...draft.style_config, font_family: event.target.value as ResumeDraft["style_config"]["font_family"] } })} value={draft.style_config.font_family}><option value="noto-sans">Noto Sans SC</option><option value="noto-serif">Noto Serif SC</option></select></label>
          </div>
          <div className="resume-pitch-panel">
            <div className="resume-edit-section-heading">
              <div>
                <p className="workspace-eyebrow">AI PITCH STUDIO</p>
                <h3>自我介绍与求职信</h3>
              </div>
              <button
                className="resume-pitch-trigger"
                disabled={pitchBusy}
                onClick={() => void generatePitch()}
                type="button"
              >
                <Sparkles size={13} />
                {pitchBusy ? "生成中…" : pitchResult ? "重新生成" : "一键生成"}
              </button>
            </div>
            {pitchResult ? (
              <div className="resume-pitch-body">
                <div className="resume-pitch-tabs" role="tablist">
                  <button aria-selected={pitchTab === "30s"} onClick={() => setPitchTab("30s")} role="tab" type="button">30秒速览</button>
                  <button aria-selected={pitchTab === "2m"} onClick={() => setPitchTab("2m")} role="tab" type="button">2分钟深度</button>
                  <button aria-selected={pitchTab === "letter"} onClick={() => setPitchTab("letter")} role="tab" type="button">求职信</button>
                </div>
                <p className="resume-pitch-text">
                  {pitchTab === "30s"
                    ? pitchResult.elevator_pitch_30s
                    : pitchTab === "2m"
                      ? pitchResult.interview_intro_2m
                      : pitchResult.cover_letter}
                </p>
                <button className="resume-pitch-copy" onClick={() => void copyPitchText()} type="button">
                  {copiedPitch ? <><Check size={13} /> 已复制</> : <><Copy size={13} /> 复制文案</>}
                </button>
              </div>
            ) : (
              <p className="resume-pitch-hint">基于本份简历真实经历，一键生成 30 秒 / 2 分钟面试自我介绍与投递求职信。</p>
            )}
          </div>
          <Link className="resume-assistant-link" href="/templates">浏览全部模板 <ChevronDown size={14} /></Link>
        </aside>
      </div>

      {historyOpen && (
        <div className="resume-history-backdrop" onClick={() => setHistoryOpen(false)}>
          <section aria-label="简历版本历史" aria-modal="true" className="resume-history-dialog" onClick={(event) => event.stopPropagation()} role="dialog">
            <div className="resume-history-heading"><div><p className="workspace-eyebrow">VERSION HISTORY</p><h2>简历版本历史</h2></div><button aria-label="关闭版本历史" onClick={() => setHistoryOpen(false)} type="button"><X size={16} /></button></div>
            {revisions.length ? <ol className="resume-revision-list">{[...revisions].sort((a, b) => b.version - a.version).map((revision) => <li key={revision.id}><div><strong>v{revision.version} <span>{revision.change_summary || "手动保存"}</span></strong><time>{formatRevisionDate(revision.created_at)}</time></div><button disabled={restoreBusy} onClick={() => void restoreRevision(revision.id)} type="button"><RotateCcw size={13} />{restoreBusy ? "恢复中…" : `恢复 v${revision.version}`}</button></li>)}</ol> : <div className="resume-history-empty">保存后的简历版本会保留在这里。</div>}
          </section>
        </div>
      )}
    </div>
  );
}
