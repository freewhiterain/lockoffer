"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ApiError, apiRequest } from "@/lib/api";
import { topicLabel } from "@/lib/format";
import { Notice } from "@/components/kit";
import { JobPicker, message, post, tailored } from "./ResumeTools";
import { fieldPath, hasEditingPrompt, readField } from "./resumeValidation";
import type { DocumentRecord, Suggestion } from "./templates";
import css from "./editor.module.css";

export type Selection = { path: string; text: string };
type Props = {
  tab: string;
  draft: DocumentRecord;
  path: string;
  selection?: Selection;
  clear: () => void;
  locate: (path: string) => void;
  showReview: () => void;
  run: (label: string, action: (current: DocumentRecord) => Promise<void>) => Promise<void>;
  replace: (current: DocumentRecord) => void;
  conflict: boolean;
};

type LibraryEntry = { id: string; title: string; chunk_count: number };
function Sources({ value, change }: { value: string[]; change: (ids: string[]) => void }) {
  const [items, setItems] = useState<LibraryEntry[]>([]);
  const [total, setTotal] = useState<number>();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  async function more() {
    setLoading(true);
    setError("");
    try {
      const result = await apiRequest<{ items: LibraryEntry[]; total: number }>(
        "/library/documents?scope=private&page_size=50&page=" + (Math.floor(items.length / 50) + 1),
      );
      setItems([...items, ...result.items]);
      setTotal(result.total);
    } catch (e) {
      setError(message(e));
    } finally {
      setLoading(false);
    }
  }
  return (
    <details
      onToggle={(e) => {
        if (e.currentTarget.open && total === undefined && !loading) void more();
      }}
    >
      <summary>附上参考资料 · {value.length} / 8</summary>
      {items.map((item) => (
        <label key={item.id} className="row">
          <input
            type="checkbox"
            disabled={!item.chunk_count || (value.length >= 8 && !value.includes(item.id))}
            checked={value.includes(item.id)}
            onChange={(e) =>
              change(e.target.checked ? [...value, item.id] : value.filter((id) => id !== item.id))
            }
          />
          {item.title}
          {!item.chunk_count && "（暂无可引用内容）"}
        </label>
      ))}
      {total === 0 && <p className="muted">可在资料库上传项目文档。</p>}
      {loading && <p role="status">正在读取资料…</p>}
      {error ? (
        <Notice retry={() => void more()}>{error}</Notice>
      ) : (
        total !== undefined &&
        items.length < total && (
          <button className="button secondary" disabled={loading} onClick={() => void more()}>
            更多资料
          </button>
        )
      )}
    </details>
  );
}

function SuggestionRow({
  item,
  draft,
  locate,
  path,
  run,
  replace,
  clear,
}: Pick<Props, "draft" | "locate" | "path" | "run" | "replace" | "clear"> & { item: Suggestion }) {
  const [text, setText] = useState(item.suggested_text ?? "");
  const [rejection, setRejection] = useState("");
  const stale = item.section_path &&
    readField(draft.content_json, fieldPath(item.section_path)) !== item.original_text;
  const edited = text !== item.suggested_text;
  const missingMetric = item.suggestion_type === "metric_missing" &&
    text.trim() === (item.suggested_text ?? "").trim();
  let warning = rejection;
  if (stale) warning = "原文已修改或删除，请重新诊断。";
  else if (hasEditingPrompt(text)) warning = "请先移除编辑提示，补充有依据的内容后再采纳。";
  else if (missingMetric) warning = "这项指标缺少依据，请先修改建议，或在正文中填写实测结果。";
  function decide(action: "accept" | "reject") {
    void run("正在处理建议", async (current) => {
      try {
        const result = await post<{ resume: DocumentRecord | null }>(
          path + "/suggestions/" + item.id + "/decide",
          { action, edited_text: action === "accept" && edited ? text : undefined },
        );
        replace({
          ...(result.resume ?? current),
          pending_suggestions: current.pending_suggestions?.filter((s) => s.id !== item.id),
        });
        if (result.resume) clear();
      } catch (error) {
        if (action === "accept" && error instanceof ApiError && error.status === 422) {
          setRejection(message(error));
          return;
        }
        throw error;
      }
    });
  }
  return (
    <article className={"stack " + css.result}>
      <h3>{item.reason}</h3>
      <p>
        <span className="muted">原文　</span>
        {item.original_text}
      </p>
      {item.evidence_source?.quote && (
        <blockquote>
          {item.evidence_source.type === "library" ? "资料" : "简历"}依据　
          {item.evidence_source.quote}
        </blockquote>
      )}
      <label className="field">
        建议改写
        <textarea
          rows={4}
          value={text}
          maxLength={1600}
          onChange={(e) => {
            setText(e.target.value);
            setRejection("");
          }}
        />
      </label>
      {text.length > 1600 && <p className="error">请精简到 1600 字以内。</p>}
      {warning && <p role="alert" className="error">{warning}</p>}
      <div className="row">
        <button
          className="button"
          disabled={!text.trim() || text.length > 1600 || !!warning}
          onClick={() => decide("accept")}
        >
          {edited ? "采纳修改稿" : "采纳"}
        </button>
        {warning && !stale && item.section_path && (
          <button className="button secondary" onClick={() => locate(item.section_path)}>
            去正文修改
          </button>
        )}
        <button className="button secondary" onClick={() => decide("reject")}>
          忽略
        </button>
      </div>
    </article>
  );
}

export function Coach({
  tab,
  draft,
  path,
  selection,
  clear,
  locate,
  showReview,
  run,
  replace,
  conflict,
}: Props) {
  const [instruction, setInstruction] = useState("");
  const [style, setStyle] = useState("polish");
  const [mode, setMode] = useState("full_review");
  const [sources, setSources] = useState<string[]>([]);
  const [summary, setSummary] = useState("");
  const suggestions = draft.pending_suggestions ?? [];
  const review = () =>
    run("正在诊断", async (current) => {
      const result = await post<{ summary_note: string; suggestions: Suggestion[] }>(
        path + "/ai-review",
        {
          mode: selection ? "rewrite_bullet" : mode,
          section_path: selection ? "/" + selection.path.replaceAll(".", "/") + "/text" : undefined,
          instruction,
          style,
          ref_doc_ids: sources,
        },
      );
      replace({
        ...current,
        pending_suggestions: [...result.suggestions, ...(current.pending_suggestions ?? [])],
      });
      setSummary(
        result.summary_note ||
          (result.suggestions.length ? "已生成改写建议。" : "本次没有新的改写建议。"),
      );
    });

  return (
    <fieldset className={css.body} disabled={conflict}>
      <div hidden={tab !== "诊断"}>
        <div className="stack">
          {selection ? (
            <div className="stack">
              <blockquote>{selection.text}</blockquote>
              <button className="button secondary" onClick={clear}>
                取消选句
              </button>
            </div>
          ) : (
            <label className="field">
              检查范围
              <select value={mode} onChange={(e) => setMode(e.target.value)}>
                <option value="full_review">整份简历</option>
                <option value="one_issue">最需改进的一点</option>
              </select>
            </label>
          )}
          <label className="field">
            改写风格
            <select value={style} onChange={(e) => setStyle(e.target.value)}>
              <option value="polish">润色表达</option>
              <option value="concise">精简句子</option>
              <option value="star">STAR 情境、任务、行动和结果</option>
            </select>
          </label>
          <label className="field">
            补充要求（选填）
            <textarea
              rows={2}
              placeholder="例如，突出我在团队中的具体贡献"
              maxLength={1200}
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
            />
          </label>
          <Sources value={sources} change={setSources} />
          <button className="button" onClick={() => void review()}>
            {selection ? "改写选中成果" : "开始诊断"}
          </button>
          {summary && <p role="status">{summary}</p>}
          {suggestions.length > 0 && (
            <p className="muted">
              待处理 {suggestions.length} 条。采纳前请核对数字、职责与原文依据。
            </p>
          )}
          {suggestions.map((item) => (
            <SuggestionRow
              key={item.id}
              item={item}
              draft={draft}
              locate={locate}
              path={path}
              run={run}
              replace={replace}
              clear={clear}
            />
          ))}
        </div>
      </div>
      <div hidden={tab !== "岗位对照"}>
        <Match
          key={draft.target_job_id}
          visible={tab === "岗位对照"}
          draft={draft}
          path={path}
          run={run}
          showReview={showReview}
          replace={replace}
        />
      </div>
    </fieldset>
  );
}

type Gap = { jd_requirement: string; advice: string; topic_key: string };
type Analysis = {
  summary_note: string;
  matched: { jd_requirement: string; resume_evidence: string }[];
  needs_clarification: {
    suggestion_id: string;
    jd_requirement: string;
    current_resume_text: string;
    section_path: string;
    reason: string;
    suggested_rewrite: string;
    evidence_quote: string;
  }[];
  real_gaps: Gap[];
};
type Pitch = {
  elevator_pitch_30s: string;
  interview_intro_2m: string;
  cover_letter: string;
  key_highlights: string[];
  used_fallback: boolean;
};

function Match({
  draft,
  visible,
  path,
  run,
  showReview,
  replace,
}: Pick<Props, "path" | "draft" | "run" | "showReview" | "replace"> & { visible: boolean }) {
  const router = useRouter();
  const [job, setJob] = useState(draft.target_job_id ?? "");
  const [raw, setRaw] = useState("");
  const [analysis, setAnalysis] = useState<Analysis>();
  const [prepared, setPrepared] = useState<number[]>([]);
  const [pitch, setPitch] = useState<Pitch>();
  const [style, setStyle] = useState("technical");
  const source = job ? { job_id: job } : { raw_jd_text: raw.trim() || undefined };
  function reset() {
    setAnalysis(undefined);
    setPitch(undefined);
    setPrepared([]);
  }
  const match = () =>
    run("正在分析岗位", async (current) => {
      const result = await post<Analysis>(path + "/jd-match", source);
      setAnalysis(result);
      setPrepared([]);
      const pending = result.needs_clarification.map((item) => ({
        id: item.suggestion_id,
        section_path: item.section_path,
        reason: item.reason,
        original_text: item.current_resume_text,
        suggested_text: item.suggested_rewrite,
        evidence_source: { type: "resume", quote: item.evidence_quote },
        suggestion_type: "jd_match",
      }));
      replace({
        ...current,
        pending_suggestions: [...pending, ...(current.pending_suggestions ?? [])],
      });
    });
  return (
    <div className="stack">
      {visible && (
        <JobPicker
          label="对照岗位"
          value={job}
          onChange={(id) => {
            setJob(id);
            reset();
          }}
        />
      )}
      {job ? (
        <p className="muted">仅用于本次对照。创建副本时会关联所选岗位并保留原稿。</p>
      ) : (
        <label className="field">
          粘贴职位描述（至少 30 字）
          <textarea
            rows={5}
            maxLength={40000}
            value={raw}
            onChange={(e) => {
              setRaw(e.target.value);
              reset();
            }}
          />
        </label>
      )}
      <div className="row">
        <button
          className="button"
          disabled={!job && raw.trim().length < 30}
          onClick={() => void match()}
        >
          分析匹配度
        </button>
        {job && (
          <button
            className="button secondary"
            onClick={() =>
              void run("正在创建副本", async () => {
                const copy = await tailored(draft.id, job);
                router.push("/resumes/" + copy.resume.id + "?review=1");
              })
            }
          >
            创建定制副本
          </button>
        )}
      </div>
      {analysis && (
        <>
          <p role="status">{analysis.summary_note}</p>
          <h3>已有证据 · {analysis.matched.length}</h3>
          {analysis.matched.map((item, i) => (
            <div key={i}>
              <strong>{item.jd_requirement}</strong>
              <p>{item.resume_evidence}</p>
            </div>
          ))}
          <h3>有待说明 · {analysis.needs_clarification.length}</h3>
          {analysis.needs_clarification.map((item) => (
            <div key={item.suggestion_id}>
              <strong>{item.jd_requirement}</strong>
              <p>{item.reason}</p>
            </div>
          ))}
          {analysis.needs_clarification.some((item) =>
            draft.pending_suggestions?.some((s) => s.id === item.suggestion_id),
          ) && (
            <button className="button secondary" onClick={showReview}>
              查看改写建议
            </button>
          )}
          <h3>需要补足 · {analysis.real_gaps.length}</h3>
          {analysis.real_gaps.map((gap, i) => (
            <div key={i} className="stack">
              <strong>
                {topicLabel(gap.topic_key)} · {gap.jd_requirement}
              </strong>
              <p>{gap.advice}</p>
              <button
                className="button secondary"
                disabled={prepared.includes(i)}
                onClick={() =>
                  void run("正在加入准备清单", async () => {
                    await post(path + "/jd-match/prepare", {
                      job_id: job || undefined,
                      jd_requirement: gap.jd_requirement,
                      topic_key: gap.topic_key,
                    });
                    setPrepared([...prepared, i]);
                  })
                }
              >
                {prepared.includes(i) ? "已加入准备清单" : "加入准备清单"}
              </button>
            </div>
          ))}
        </>
      )}
      <div className={"stack " + css.result}>
        <h3>自我介绍与求职信</h3>
        <label className="field">
          表达风格
          <select value={style} onChange={(e) => setStyle(e.target.value)}>
            <option value="technical">技术细节</option>
            <option value="story">故事叙述</option>
            <option value="concise">简洁直接</option>
          </select>
        </label>
        {!job && raw.length > 12000 && <p>生成文稿只使用前 12,000 字。</p>}
        <button
          className="button secondary"
          onClick={() =>
            void run("正在生成文稿", async () => {
              setPitch(
                await post<Pitch>(path + "/pitch", {
                  style,
                  ...(job ? source : { raw_jd_text: raw.trim().slice(0, 12000) || undefined }),
                }),
              );
            })
          }
        >
          生成文稿
        </button>
        {pitch && (
          <>
            {pitch.used_fallback && <p role="status">当前为备用范文，请核实内容并补充真实经历。</p>}
            <h3>30 秒自我介绍</h3>
            <p>{pitch.elevator_pitch_30s}</p>
            <h3>2 分钟面试介绍</h3>
            <p>{pitch.interview_intro_2m}</p>
            <h3>求职信</h3>
            <p>{pitch.cover_letter}</p>
            <h3>表达重点</h3>
            {pitch.key_highlights.map((text, i) => (
              <p key={i}>{text}</p>
            ))}
          </>
        )}
      </div>
    </div>
  );
}
