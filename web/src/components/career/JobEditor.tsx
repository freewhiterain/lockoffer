"use client";

import { useState, type FormEvent } from "react";
import { Plus, RefreshCw, X } from "lucide-react";
import { Dialog, Notice } from "@/components/kit";
import { ROLE_OPTIONS } from "@/lib/format";
import { save, useAction } from "./workflow";
import css from "./career.module.css";

export const employment: Record<string, string> = {
  full_time: "全职",
  campus: "校招",
  internship: "实习",
  contract: "合同制",
  part_time: "兼职",
  unspecified: "其他",
};

type Requirement = { text: string; skill_tag: string; must_have: boolean; type: string };
type JobFields = {
  company: string;
  title: string;
  city: string | null;
  salary_range: string | null;
  employment_type: string;
  role_category: string;
  parsed_requirements: Requirement[];
};
export type Job = JobFields & {
  role_key?: string | null;
  id: string;
  raw_text: string;
  source_url: string | null;
  applications: { id: string; stage: string }[];
  cached?: boolean;
};

const blank: JobFields = {
  company: "",
  title: "",
  city: "",
  salary_range: "",
  employment_type: "unspecified",
  role_category: "unspecified",
  parsed_requirements: [],
};
const modes = { paste: "粘贴描述", link: "招聘链接", manual: "手动填写" };
type Mode = keyof typeof modes;
const titles = { company: "公司", title: "职位", city: "城市", salary_range: "薪资范围" };

function Requirements({ rows, change }: { rows: Requirement[]; change: (rows: Requirement[]) => void }) {
  function patch(index: number, value: Partial<Requirement>) {
    change(rows.map((row, i) => (i === index ? { ...row, ...value } : row)));
  }
  return (
    <div className="stack">
      <div className="row between">
        <strong>岗位要求</strong>
        <button
          type="button"
          className="button ghost"
          disabled={rows.length >= 60}
          onClick={() => change([...rows, { text: "", must_have: true, skill_tag: "", type: "skill" }])}
        >
          <Plus size={16} />
          添加要求
        </button>
      </div>
      {rows.map((row, i) => (
        <div key={i} className={css.requirement}>
          <input
            aria-label={"要求 " + (i + 1)}
            value={row.text}
            placeholder="熟悉数据库事务"
            required
            maxLength={600}
            onChange={(e) => patch(i, { text: e.target.value })}
          />
          <input
            aria-label={"技能 " + (i + 1)}
            value={row.skill_tag}
            placeholder="技能标签"
            required
            maxLength={80}
            onChange={(e) => patch(i, { skill_tag: e.target.value })}
          />
          <label>
            <input
              type="checkbox"
              checked={row.must_have}
              onChange={(e) => patch(i, { must_have: e.target.checked })}
            />{" "}
            必备
          </label>
          <button
            aria-label={"移除要求 " + (i + 1)}
            type="button"
            className="button ghost"
            onClick={() => change(rows.filter((_, n) => n !== i))}
          >
            <X size={16} />
          </button>
        </div>
      ))}
    </div>
  );
}

export function JobEditor({
  job,
  close,
  saved,
}: {
  job?: Job;
  close: () => void;
  saved: (job: Job) => void;
}) {
  const action = useAction();
  const [mode, setMode] = useState<Mode>(job ? "manual" : "paste");
  const [raw, setRaw] = useState("");
  const [url, setUrl] = useState("");
  const [draft, setDraft] = useState<JobFields>(() => {
    if (!job) return blank;
    const { company, title, city, salary_range, role_category, employment_type, parsed_requirements } =
      job;
    return { company, title, city, salary_range, role_category, employment_type, parsed_requirements };
  });
  const [proposal, setProposal] = useState<Partial<JobFields>>();
  function reparse() {
    if (!job) return;
    void action.run(async () => {
      const preview = await save<{ proposed_changes: Partial<JobFields> }>(
        "/jobs/" + job.id + "/reparse",
        "POST",
      );
      setProposal(preview.proposed_changes);
    });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    await action.run(async () => {
      if (mode === "manual") {
        if (!draft.company.trim() || !draft.title.trim()) throw new Error("请填写公司与职位名称");
        if (draft.parsed_requirements.some((r) => !r.text.trim() || !r.skill_tag.trim()))
          throw new Error("请填写每条岗位要求和技能标签");
      }
      if (!job && mode !== "link" && !raw.trim()) throw new Error("请填写岗位描述");
      if (mode === "paste" && Array.from(raw.trim()).length < 30)
        throw new Error("请粘贴至少 30 字的招聘原文");
      if (job) {
        const patch: Partial<JobFields> = {};
        for (const key of Object.keys(blank) as (keyof JobFields)[]) {
          if (JSON.stringify(job[key]) !== JSON.stringify(draft[key]))
            Object.assign(patch, { [key]: draft[key] });
        }
        if (!Object.keys(patch).length) return close();
        return saved(await save<Job>("/jobs/" + job.id, "PATCH", patch));
      }
      if (mode === "manual") {
        saved(await save<Job>("/jobs", "POST", { ...draft, raw_text: raw.trim() }));
      } else {
        saved(
          await save<Job>(
            "/jobs/parse",
            "POST",
            mode === "link" ? { source_url: url.trim() } : { raw_text: raw.trim() },
          ),
        );
      }
    });
  }

  const roleKnown = ROLE_OPTIONS.some((o) => o.value === draft.role_category);
  return (
    <Dialog title={job ? "编辑岗位" : "收集岗位"} wide onClose={() => !action.busy && close()}>
      <form className="stack" onSubmit={submit}>
        <fieldset disabled={action.busy} aria-busy={action.busy} className="stack">
          {!job && (
            <div className={"tabs " + css.modes} role="group" aria-label="收集方式">
              {(Object.keys(modes) as Mode[]).map((id) => (
                <button
                  key={id}
                  type="button"
                  aria-pressed={mode === id}
                  onClick={() => {
                    setMode(id);
                    action.clear();
                  }}
                >
                  {modes[id]}
                </button>
              ))}
            </div>
          )}
          {mode === "manual" && (
            <>
              <div className={css.grid}>
                {Object.entries(titles).map(([key, title]) => {
                  const field = key as keyof typeof titles;
                  const required = field === "company" || field === "title";
                  return (
                    <label key={field} className="field">
                      {title}
                      <input
                        data-initial-focus={field === "company" ? "" : undefined}
                        required={required}
                        value={draft[field] ?? ""}
                        maxLength={required ? 120 : 60}
                        onChange={(e) => setDraft({ ...draft, [field]: e.target.value })}
                      />
                    </label>
                  );
                })}
                <label className="field">
                  职位方向
                  <select
                    value={draft.role_category}
                    onChange={(e) => setDraft({ ...draft, role_category: e.target.value })}
                  >
                    <option value="unspecified">未指定</option>
                    {!roleKnown && draft.role_category !== "unspecified" && (
                      <option>{draft.role_category}</option>
                    )}
                    {ROLE_OPTIONS.map((o) => (
                      <option key={o.value} value={o.value}>
                        {o.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  用工类型
                  <select
                    value={draft.employment_type}
                    onChange={(e) => setDraft({ ...draft, employment_type: e.target.value })}
                  >
                    {Object.entries(employment).map(([key, label]) => (
                      <option key={key} value={key}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <Requirements
                rows={draft.parsed_requirements}
                change={(rows) => setDraft({ ...draft, parsed_requirements: rows })}
              />
            </>
          )}
          {job ? (
            <>
              <details className={css.disclosure}>
                <summary>招聘原文</summary>
                <p className={css.prose}>{job.raw_text}</p>
              </details>
              {proposal && (
                <div className={css.soft}>
                  {Object.keys(proposal).length ? (
                    <>
                      <strong>建议调整的字段</strong>
                      {Object.entries(proposal).map(([key, value]) => (
                        <p key={key}>
                          {
                            {
                              ...titles,
                              role_category: "职位方向",
                              employment_type: "用工类型",
                              parsed_requirements: "岗位要求",
                            }[key as keyof JobFields]
                          }
                        　
                          {Array.isArray(value)
                            ? value.map((r) => r.text).join("、")
                            : value == null
                              ? "未填写"
                              : key === "role_category"
                                ? (ROLE_OPTIONS.find((option) => option.value === value)?.label ?? value)
                                : key === "employment_type"
                                  ? (employment[value] ?? value)
                                  : value}
                        </p>
                      ))}
                      <button
                        type="button"
                        className="button secondary"
                        onClick={() => {
                          setDraft({ ...draft, ...proposal });
                          setProposal(undefined);
                        }}
                      >
                        填入表单，保存后生效
                      </button>
                    </>
                  ) : (
                    <span>没有新的调整建议。</span>
                  )}
                </div>
              )}
            </>
          ) : mode === "link" ? (
            <label className="field">
              招聘链接
              <input
                data-initial-focus
                required
                type="url"
                maxLength={2048}
                pattern="https?://.+"
                placeholder="https://"
                value={url}
                onChange={(e) => setUrl(e.target.value)}
              />
            </label>
          ) : (
            <label className="field">
              岗位描述
              <textarea
                data-initial-focus={mode === "paste" ? "" : undefined}
                rows={mode === "manual" ? 4 : 9}
                value={raw}
                maxLength={40000}
                required
                minLength={mode === "manual" ? 1 : 30}
                onChange={(e) => setRaw(e.target.value)}
                placeholder={
                  mode === "manual"
                    ? "记录职责和招聘要求"
                    : "粘贴至少 30 字的招聘原文，包含公司、职位和岗位要求"
                }
              />
              <span className="muted">{raw.length.toLocaleString()} / 40,000</span>
            </label>
          )}
        </fieldset>
        {action.error && <Notice>{action.error}</Notice>}
        <div className={css.actions}>
          {job && (
            <button className="button ghost" type="button" disabled={action.busy} onClick={reparse}>
              <RefreshCw size={15} />
              重新解析
            </button>
          )}
          <button disabled={action.busy} className="button">
            {action.busy ? "处理中…" : mode === "manual" ? "保存岗位" : "解析并保存"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
