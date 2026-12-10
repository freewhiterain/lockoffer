"use client";

import { ArrowLeft, ArrowRight, BookOpenCheck, Search } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { clearAuthSession, loadAuthSession } from "@/lib/auth";

interface RubricPoint {
  point: string;
  weight?: number;
  detail?: string;
}

interface BankQuestion {
  id: string;
  topic_label: string;
  domain_group: string;
  role_category: string;
  difficulty_level: number;
  company_tags: string[];
  question_text: string;
  rubric: RubricPoint[];
  followups: string[];
  common_pitfalls?: string[];
  reference_outline?: string;
}

interface QuestionBankResponse {
  items: BankQuestion[];
  total: number;
  page: number;
  page_size: number;
}

const ROLE_FILTERS = [
  ["", "全部"], ["backend", "后端"], ["algorithm", "AI与算法"],
  ["frontend", "前端"], ["data", "数据"], ["behavior", "行为面"],
  ["pm", "产品"], ["design", "设计"], ["ops", "运营"],
] as const;
const DIFFICULTY_FILTERS = [["", "全部"], ["1", "L1 基础"], ["2", "L2 进阶"], ["3", "L3 架构"]] as const;
const PAGE_SIZE = 20;

function difficultyLabel(level: number) {
  return `L${level}`;
}

export default function QuestionBankPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [questions, setQuestions] = useState<BankQuestion[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [query, setQuery] = useState("");
  const [submittedQuery, setSubmittedQuery] = useState("");
  const [role, setRole] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [showFramework, setShowFramework] = useState(false);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      setLoading(false);
      return;
    }
    setToken(session.access_token);
  }, [router]);

  const loadQuestions = useCallback(async (accessToken: string) => {
    setLoading(true);
    const params = new URLSearchParams({ page: String(page), page_size: String(PAGE_SIZE) });
    if (submittedQuery.trim()) params.set("q", submittedQuery.trim());
    if (role) params.set("role_category", role);
    if (difficulty) params.set("difficulty_level", difficulty);
    try {
      const result = await apiRequest<QuestionBankResponse>(`/interviews/question-bank?${params.toString()}`, {
        accessToken,
      });
      setQuestions(result.items);
      setTotal(result.total);
      setSelectedId((current) => result.items.some((item) => item.id === current) ? current : result.items[0]?.id ?? null);
      setError(null);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) {
        clearAuthSession();
        router.replace("/login");
      }
      setQuestions([]);
      setTotal(0);
      setError(cause instanceof ApiError ? cause.message : "题库暂时无法读取，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, [difficulty, page, role, router, submittedQuery]);

  useEffect(() => {
    if (token) void loadQuestions(token);
  }, [loadQuestions, token]);

  const selected = useMemo(
    () => questions.find((question) => question.id === selectedId) ?? questions[0] ?? null,
    [questions, selectedId],
  );
  const pageCount = Math.max(1, Math.ceil(total / PAGE_SIZE));

  useEffect(() => {
    setShowFramework(false);
  }, [selected?.id]);

  function chooseQuestion(question: BankQuestion) {
    setSelectedId(question.id);
  }

  function selectRole(value: string) {
    setRole(value);
    setPage(1);
  }

  function selectDifficulty(value: string) {
    setDifficulty(value);
    setPage(1);
  }

  return (
    <section className="career-page qb-page" aria-labelledby="qb-title">
      <header className="qb-toolbar">
        <div className="qb-heading">
          <span className="qb-mark" aria-hidden="true"><BookOpenCheck size={19} /></span>
          <h1 id="qb-title">精修题库</h1>
          <span className="qb-total">共 {total} 题</span>
        </div>
        <form className="qb-search" onSubmit={(event) => { event.preventDefault(); setSubmittedQuery(query); setPage(1); }}>
          <Search size={15} aria-hidden="true" />
          <input aria-label="搜索题目" onChange={(event) => setQuery(event.target.value)} placeholder="搜索题目或考点" role="searchbox" value={query} />
          <button type="submit">搜索</button>
        </form>
        <div className="qb-filter-row" aria-label="岗位方向">
          <span className="qb-filter-label">方向</span>
          {ROLE_FILTERS.map(([value, label]) => (
            <button aria-pressed={role === value} className={role === value ? "qb-filter is-active" : "qb-filter"} key={value || "all-role"} onClick={() => selectRole(value)} type="button">{label}</button>
          ))}
        </div>
        <div className="qb-filter-row" aria-label="题目难度">
          <span className="qb-filter-label">难度</span>
          {DIFFICULTY_FILTERS.map(([value, label]) => (
            <button aria-pressed={difficulty === value} className={difficulty === value ? "qb-filter is-active" : "qb-filter"} key={value || "all-difficulty"} onClick={() => selectDifficulty(value)} type="button">{label}</button>
          ))}
        </div>
      </header>

      {error && <p className="career-error" role="alert">{error}</p>}
      <div className="qb-columns">
        <section aria-label="题目列表" className="qb-list-panel">
          <div className="qb-question-list">
            {loading ? <p className="qb-state" role="status">正在整理题目…</p> : questions.length ? questions.map((question) => (
              <button aria-pressed={selected?.id === question.id} className={selected?.id === question.id ? "qb-question-card is-active" : "qb-question-card"} key={question.id} onClick={() => chooseQuestion(question)} type="button">
                <span className="qb-card-top"><strong>{question.topic_label}</strong><span className={`qb-level qb-level-${question.difficulty_level}`}>{difficultyLabel(question.difficulty_level)}</span></span>
                <span className="qb-company-tags">{question.company_tags?.map((company) => <span key={company}>{company}</span>)}</span>
                <span className="qb-question-preview">{question.question_text}</span>
              </button>
            )) : <p className="qb-state">没有找到符合条件的题目</p>}
          </div>
          <footer className="qb-pagination">
            <button disabled={page <= 1 || loading} onClick={() => setPage((current) => Math.max(1, current - 1))} type="button"><ArrowLeft size={14} />上一页</button>
            <span>第 {page}/{pageCount} 页</span>
            <button disabled={page >= pageCount || loading} onClick={() => setPage((current) => Math.min(pageCount, current + 1))} type="button">下一页<ArrowRight size={14} /></button>
          </footer>
        </section>

        <section aria-label="题目详情" className="qb-detail-panel">
          {selected ? <article className="qb-detail-scroll" key={selected.id}>
            <div className="qb-detail-badges">
              <span className="qb-domain-badge">{selected.domain_group}</span>
              <span>{selected.topic_label}</span>
              <span className={`qb-level qb-level-${selected.difficulty_level}`}>{difficultyLabel(selected.difficulty_level)}</span>
              {selected.company_tags?.map((company) => <span className="qb-company-badge" key={company}>{company}</span>)}
            </div>
            <h2>{selected.question_text}</h2>
            <section className="qb-detail-section">
              <h3>标准采分点</h3>
              {selected.rubric?.length ? <ul className="qb-rubric-list">{selected.rubric.map((point, index) => <li key={`${point.point}-${index}`}>
                <div><strong>{point.point}</strong><span className="qb-weight">{point.weight ?? 0}%</span></div>
                {point.detail && <p>{point.detail}</p>}
              </li>)}</ul> : <p className="qb-muted">暂无采分点</p>}
            </section>
            <section className="qb-detail-section">
              <h3>递进追问链</h3>
              {selected.followups?.length ? <ol className="qb-followup-list">{selected.followups.map((followup, index) => <li key={`${followup}-${index}`}><span>{index + 1}</span>{followup}</li>)}</ol> : <p className="qb-muted">暂无追问</p>}
            </section>
            {!!selected.common_pitfalls?.length && <section className="qb-detail-section">
              <h3>常见盲区</h3>
              <ul className="qb-pitfall-list">{selected.common_pitfalls.map((pitfall) => <li key={pitfall}>{pitfall}</li>)}</ul>
            </section>}
            <section className="qb-framework">
              <button aria-expanded={showFramework} onClick={() => setShowFramework((value) => !value)} type="button">{showFramework ? "收起参考思路" : "显示参考思路"}</button>
              {showFramework && <p>{selected.reference_outline || "暂无参考思路"}</p>}
            </section>
          </article> : <div className="qb-state">{loading ? "正在读取题目…" : "选择一道题目查看详情"}</div>}
          <footer className="qb-detail-footer"><Link className="button button-primary" href="/interviews">开始模拟面试<ArrowRight size={15} /></Link></footer>
        </section>
      </div>
    </section>
  );
}
