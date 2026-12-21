"use client";

import React, { Suspense, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowUpRight, BookOpenCheck, ChevronDown, Search, X } from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { levels, Pager, roles, useData } from "@/components/interviews/shared";
import Discovery from "@/components/interviews/Discovery";
import s from "@/components/interviews/practice.module.css";
import type { QuestionBankItem, QuestionBankListResponse } from "@/lib/types";
import { topicLabel } from "@/lib/format";

function Outline({ item }: { item: QuestionBankItem }) {
  const [show, setShow] = useState(false);
  return (
    <article className="panel stack">
      <div className="row">
        <span className="badge">{item.topic_label}</span>
        <span className="muted">
          {levels[item.difficulty_level - 1]} · {item.domain_group}
        </span>
      </div>
      <h2>{item.question_text}</h2>
      {item.company_tags?.length > 0 && (
        <small className="muted">{item.company_tags.join(" / ")}</small>
      )}
      <Link href={"/interviews?focus=" + encodeURIComponent(item.topic_key)} className="button">
        练习这个考点
        <ArrowUpRight size={16} />
      </Link>
      {item.rubric?.length > 0 && (
        <>
          <hr className={s.rule} />
          <h3>评分要点</h3>
          <div className={s.rows}>
            {item.rubric.map((rule, i) => (
              <section key={i} className={s.item}>
                <div className="between">
                  <strong>{rule.point}</strong>
                  <span className={s.number}>{rule.weight} 分</span>
                </div>
                {rule.detail && <p className="muted">{rule.detail}</p>}
              </section>
            ))}
          </div>
        </>
      )}
      {item.reference_outline && (
        <>
          <button
            type="button"
            className="button secondary"
            aria-expanded={show}
            aria-controls="answer-outline"
            onClick={() => setShow(!show)}
          >
            <BookOpenCheck size={16} />
            参考回答框架 <ChevronDown size={16} style={{ transform: show ? "rotate(180deg)" : "" }} />
          </button>
          {show && (
            <p id="answer-outline" className={s.callout + " " + s.answer}>
              {item.reference_outline}
            </p>
          )}
        </>
      )}
      {item.followups?.length > 0 && (
        <details>
          <summary>递进追问 · {item.followups.length}</summary>
          {item.followups.map((q, i) => (
            <p key={i}>
              {i + 1}. {q}
            </p>
          ))}
        </details>
      )}
      {item.common_pitfalls?.length > 0 && (
        <div className={s.callout + " " + s.amber}>
          <strong>容易忽略的地方</strong>
          {item.common_pitfalls.map((q, i) => (
            <p key={i}>{q}</p>
          ))}
        </div>
      )}
    </article>
  );
}

function Bank({ focus }: { focus: string }) {
  const [filter, setFilter] = useState({
    q: "",
    role_category: "",
    difficulty_level: "",
    topic_key: focus,
  });
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState("");
  const detail = useRef<HTMLDivElement>(null);
  const params = new URLSearchParams({ page: String(page), page_size: "12" });
  for (const [key, value] of Object.entries(filter)) if (value) params.set(key, value);
  const { data, error, reload } = useData<QuestionBankListResponse>(
    "/interviews/question-bank?" + params,
  );
  const active = data?.items.find((item) => item.id === selected) ?? data?.items[0];
  const reset = (n: number) => {
    setPage(n);
    setSelected("");
  };
  return (
    <>
      <form
        className={s.filters}
        onSubmit={(event) => {
          event.preventDefault();
          const form = new FormData(event.currentTarget);
          setFilter({
            ...filter,
            q: String(form.get("q")).trim(),
            role_category: String(form.get("role")),
            difficulty_level: String(form.get("level")),
          });
          reset(1);
        }}
      >
        <label className="field">
          搜索题目
          <input name="q" placeholder="输入考点或关键词，例如分布式锁" maxLength={200} />
        </label>
        <label className="field">
          岗位方向
          <select name="role">
            <option value="">全部岗位</option>
            {roles.map((r) => (
              <option value={r.value} key={r.value}>
                {r.label}
              </option>
            ))}
          </select>
        </label>
        <label className="field">
          题目难度
          <select name="level">
            <option value="">全部难度</option>
            {levels.map((v, i) => (
              <option key={v} value={i + 1}>
                L{i + 1} {v}
              </option>
            ))}
          </select>
        </label>
        <button className="button">
          <Search size={16} />
          搜索
        </button>
      </form>
      {filter.topic_key && (
        <div className="row">
          <button
            className="button secondary"
            onClick={() => {
              setFilter({ ...filter, topic_key: "" });
              reset(1);
            }}
          >
            {topicLabel(filter.topic_key)} <X size={14} /> 取消考点筛选
          </button>
        </div>
      )}
      {error ? (
        <Notice retry={reload}>{error}</Notice>
      ) : !data ? (
        <Loading />
      ) : !active ? (
        <div className="panel empty">
          没有匹配的题目。可以调整筛选条件，或到「按岗位找题」查找其他来源。
        </div>
      ) : (
        <div className={s.reading}>
          <div className="panel stack">
            <div className="between">
              <strong>题目目录</strong>
              <span className="muted">共 {data.total} 道</span>
            </div>
            <div className={s.rows + " " + s.picker} key={params.toString()}>
              {data.items.map((item, i) => (
                <button
                  key={item.id}
                  aria-pressed={item.id === active.id}
                  className={s.paper}
                  onClick={() => {
                    setSelected(item.id);
                    if (window.matchMedia?.("(max-width: 1090px)").matches) detail.current?.focus();
                  }}
                >
                  <span className={s.number}>
                    {String((page - 1) * data.page_size + i + 1).padStart(2, "0")}
                  </span>
                  <span>
                    <small>
                      {item.topic_label} · {levels[item.difficulty_level - 1]}
                    </small>
                    {item.question_text}
                  </span>
                </button>
              ))}
            </div>
            <Pager result={data} onPage={reset} />
          </div>
          <div className={s.details} ref={detail} tabIndex={-1}>
            <Outline key={active.id} item={active} />
          </div>
        </div>
      )}
    </>
  );
}
function Catalogue() {
  const params = useSearchParams();
  const focus = params.get("focus") || "";
  const router = useRouter();
  const tabs = ["", "discover", "personal"];
  const tab = Math.max(0, tabs.indexOf(params.get("tab") ?? ""));
  function choose(index: number) {
    if (tab === index) return;
    const next = new URLSearchParams(params.toString());
    if (index) next.set("tab", tabs[index]);
    else next.delete("tab");
    router.push("/question-bank" + (next.size ? "?" + next : ""), { scroll: false });
  }
  return (
    <div className={"page " + s.workspace}>
      <header className="heading">
        <div>
          <h1>面试题库</h1>
          <p>先试着说出你的答案，再对照评分要点。</p>
        </div>
        <Link href="/interviews?tab=mistakes" className="button secondary">
          我的错题本
        </Link>
      </header>
      <div className="tabs" role="tablist" aria-label="题目来源">
        {["精修题库", "按岗位找题", "个人题库"].map((v, i) => (
          <button
            role="tab"
            key={v}
            id={"source-" + i}
            aria-selected={i === tab}
            aria-controls="question-panel"
            tabIndex={i === tab ? 0 : -1}
            onClick={() => choose(i)}
            onKeyDown={(event) => {
              const next = {
                ArrowRight: (i + 1) % tabs.length,
                ArrowLeft: (i + tabs.length - 1) % tabs.length,
                Home: 0,
                End: tabs.length - 1,
              }[event.key];
              if (typeof next !== "number") return;
              event.preventDefault();
              document.getElementById("source-" + next)?.focus();
              choose(next);
            }}
          >
            {v}
          </button>
        ))}
      </div>
      <div id="question-panel" className="stack" role="tabpanel" aria-labelledby={"source-" + tab}>
        {tab === 0 ? <Bank focus={focus} key={focus} /> : <Discovery key={tab} personal={tab === 2} />}
      </div>
    </div>
  );
}
export default function QuestionBankPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Catalogue />
    </Suspense>
  );
}
