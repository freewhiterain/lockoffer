"use client";

import React, { useState } from "react";
import Link from "next/link";
import { ExternalLink, Globe2, Search, ThumbsUp, Flag, EyeOff, RotateCcw } from "lucide-react";
import { ApiError, apiRequest } from "@/lib/api";
import { formatShortDate } from "@/lib/format";
import { Dialog, Loading, Notice } from "@/components/kit";
import { Pager, post, useData, useTask, type Result } from "./shared";
import s from "./practice.module.css";

const bank = "/interviews/question-bank";
const labels = { useful: "有用", irrelevant: "不相关", incorrect: "有误" };
const sources = {
  web: "网络资料",
  question_bank: "精修题库",
  library_doc: "知识库",
  reviewed_practice: "审核练习",
};
type Vote = keyof typeof labels;
type ContributionPreview = { question_text: string; url: string; feedback: Vote };
type Question = {
  source_id: string;
  source_type?: keyof typeof sources;
  role_key?: string;
  title: string;
  question_text: string;
  topic_key?: string;
  url?: string;
  fetched_at?: string;
  feedback?: Vote | null;
  shared?: boolean;
};
type Results = { items: Question[]; note: string; role_title: string; web_status: string };
const put = <T,>(id: string, action: string, body: unknown) =>
  apiRequest<T>(bank + "/candidates/" + id + "/" + action, {
    method: "PUT",
    body: JSON.stringify(body),
  });

function Candidate({ item, onChange }: { item: Question; onChange?: () => void }) {
  const [feedback, setFeedback] = useState(item.feedback);
  const [shared, setShared] = useState(!!item.shared);
  const [displayed, setDisplayed] = useState<ContributionPreview>();
  const [conflict, setConflict] = useState(false);
  const { busy, error, run, clearError } = useTask();
  const id = item.source_id;
  const url = item.url && /^https?:\/\//i.test(item.url) && URL.canParse(item.url) ? item.url : undefined;
  const vote = (value: Vote | null) =>
    run(async () => {
      const result = await put<{ feedback: Vote | null }>(id, "feedback", { feedback: value });
      setFeedback(result.feedback);
      setShared(false);
      onChange?.();
    });
  const contribute = (preview?: ContributionPreview) =>
    run(async () => {
      const body = preview ? { enabled: true, displayed: preview } : { enabled: false };
      try {
        const result = await put<{ shared: boolean }>(id, "contribution", body);
        setShared(result.shared);
      } catch (err) {
        if (preview && err instanceof ApiError && err.status === 409) setConflict(true);
        throw err;
      }
      setDisplayed(undefined);
      onChange?.();
    });
  const closePreview = () => {
    if (busy) return;
    setDisplayed(undefined);
    if (conflict) onChange?.();
  };
  const web = !item.source_type || item.source_type === "web";
  return (
    <article className={s.item}>
      <div className="between">
        <small className={s.stamp}>{item.role_key ?? sources[item.source_type ?? "web"]}</small>
        {item.fetched_at && <small className="muted">{formatShortDate(item.fetched_at)}</small>}
      </div>
      <h3>{item.question_text}</h3>
      {url ? (
        <a className={s.link} href={url} target="_blank" rel="noreferrer">
          {item.title || "原始来源"}
          <ExternalLink size={14} />
        </a>
      ) : (
        <small className="muted">{item.title}</small>
      )}
      {item.topic_key && (
        <Link href={"/interviews?focus=" + encodeURIComponent(item.topic_key)} className={s.link}>
          练习这个考点
        </Link>
      )}
      {web && (
        <div className="row">
          {(
            [
              ["useful", ThumbsUp],
              ["irrelevant", EyeOff],
              ["incorrect", Flag],
            ] as const
          ).map(([key, Icon]) => (
            <button
              key={key}
              className={key === feedback ? "button" : "button secondary"}
              disabled={busy || key === feedback}
              aria-pressed={key === feedback}
              onClick={() => vote(key)}
            >
              <Icon size={14} />
              {labels[key]}
            </button>
          ))}
          {feedback && (
            <button className="button ghost" disabled={busy} onClick={() => vote(null)}>
              <RotateCcw size={14} />
              撤销评价
            </button>
          )}
          {onChange && (shared || (feedback && url)) && (
            <button
              className={s.link}
              disabled={busy}
              onClick={() => {
                if (shared) return contribute();
                if (feedback && url) {
                  clearError();
                  setDisplayed({ question_text: item.question_text, url, feedback });
                }
              }}
            >
              {shared ? "撤回贡献" : "贡献到审核池"}
            </button>
          )}
        </div>
      )}
      {error && !displayed && <Notice>{error}</Notice>}
      {displayed && (
        <Dialog title="确认贡献这道题？" onClose={closePreview}>
          <div className="stack">
            <p>{displayed.question_text}</p>
            <a className={s.link} href={displayed.url} target="_blank" rel="noreferrer">
              {new URL(displayed.url).hostname}
              <ExternalLink size={14} />
            </a>
            <p className="muted">
              共享题目、来源域名和当前评价「{labels[displayed.feedback]}
              」供汇总审核。可以随时撤回，已独立编写的正式题会保留。
            </p>
            {error && <Notice>{error}</Notice>}
            {conflict ? (
              <button className="button" onClick={closePreview} disabled={busy}>
                刷新个人题库
              </button>
            ) : (
              <div className="row">
                <button className="button secondary" onClick={closePreview} disabled={busy}>
                  保留私有
                </button>
                <button className="button" onClick={() => contribute(displayed)} disabled={busy}>
                  确认贡献
                </button>
              </div>
            )}
          </div>
        </Dialog>
      )}
    </article>
  );
}

function Personal() {
  const [filter, setFilter] = useState("");
  const [page, setPage] = useState(1);
  const params = new URLSearchParams({ page: String(page), page_size: "10" });
  if (filter === "shared") params.set("shared_only", "true");
  else if (filter) params.set("feedback", filter);
  const { data, reload, error } = useData<Result<Question>>(bank + "/candidates?" + params);
  return (
    <>
      <div className="between">
        <p className="muted">包含最近的联网题和你评价过的题。更改或撤销评价时，会同步撤回贡献。</p>
        <label className="field">
          <select
            aria-label="评价筛选"
            value={filter}
            onChange={(e) => {
              setFilter(e.target.value);
              setPage(1);
            }}
          >
            <option value="">全部联网题</option>
            {Object.entries(labels).map(([k, l]) => (
              <option value={k} key={k}>
                {l}
              </option>
            ))}
            <option value="shared">已贡献</option>
          </select>
        </label>
      </div>
      {error ? (
        <Notice retry={reload}>{error}</Notice>
      ) : !data ? (
        <Loading />
      ) : (
        <div className="panel stack">
          {!data.items.length ? (
            filter ? (
              <div className="empty">
                <p>当前筛选下没有题目。</p>
                <button
                  className="button secondary"
                  onClick={() => {
                    setFilter("");
                    setPage(1);
                  }}
                >
                  清除筛选
                </button>
              </div>
            ) : (
              <p className="empty">这里还没有题目。可先在「按岗位找题」开启联网补充。</p>
            )
          ) : (
            <div className={s.rows}>
              {data.items.map((q) => (
                <Candidate key={q.source_id} item={q} onChange={reload} />
              ))}
            </div>
          )}
          <Pager result={data} onPage={setPage} />
        </div>
      )}
    </>
  );
}

export default function Discovery({ personal }: { personal: boolean }) {
  const { busy, error, run } = useTask();
  const [result, setResult] = useState<Results>();
  const [role, setRole] = useState("");
  const [web, setWeb] = useState(false);
  if (personal) return <Personal />;
  return (
    <>
      <form
        className="panel stack"
        onSubmit={(e) => {
          e.preventDefault();
          setResult(undefined);
          void run(async () => {
            setResult(
              await post<Results>(bank + "/discover", {
                role_title: role.trim(),
                allow_web: web,
                limit: 5,
              }),
            );
          });
        }}
      >
        <label className="field">
          公开岗位名称
          <input
            required
            minLength={2}
            maxLength={48}
            value={role}
            onChange={(e) => setRole(e.target.value)}
            placeholder="例如，嵌入式开发工程师"
          />
        </label>
        <div className="between">
          <label>
            <input type="checkbox" checked={web} onChange={(e) => setWeb(e.target.checked)} />
            <Globe2 size={16} />
            本地题目不足时，允许联网补充
          </label>
          <button className="button" disabled={busy || role.trim().length < 2}>
            <Search size={16} />
            {busy ? "正在查题…" : "查找面试题"}
          </button>
        </div>
        <p className="muted">
          联网时会把岗位词发送至搜索服务，请勿填写个人信息。网络资料仅供参考，评价默认私有。可以在个人题库查看和撤销。
        </p>
        {error && <Notice>{error}</Notice>}
      </form>
      {result && (
        <section className="panel stack">
          <div className="between">
            <h2>{result.role_title}</h2>
            <span className="badge">{result.items.length} 道题</span>
          </div>
          <p role="status" className={s.callout}>
            {result.note}
          </p>
          <div className={s.rows}>
            {result.items.map((q) => (
              <Candidate key={q.source_id} item={q} />
            ))}
          </div>
        </section>
      )}
    </>
  );
}
