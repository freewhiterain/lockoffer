"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronLeft, ChevronRight, FileText, Search } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import type { LibraryDocListResponse } from "@/lib/types";
import { useResource } from "./useChat";
import s from "./chat.module.css";

export type Source = { id: string; title: string };
export default function SourcePicker({
  selected,
  onApply,
  close,
}: {
  selected: Source[];
  onApply: (value: Source[]) => void;
  close: () => void;
}) {
  const [chosen, setChosen] = useState(selected);
  const [term, setTerm] = useState("");
  const [search, setSearch] = useState("");
  const [scope, setScope] = useState("all");
  const [page, setPage] = useState(1);
  const query = new URLSearchParams({ scope, page: String(page), page_size: "10" });
  if (search) query.set("q", search);
  const { data, error, retry } = useResource<LibraryDocListResponse>("/library/documents?" + query);
  return (
    <Dialog title="引用资料" onClose={close} wide>
      <div className="stack">
        <form
          className={s.search}
          onSubmit={(e) => {
            e.preventDefault();
            setSearch(term.trim());
            setPage(1);
          }}
        >
          <input
            aria-label="搜索资料"
            data-initial-focus
            maxLength={256}
            placeholder="搜索资料标题"
            value={term}
            onChange={(e) => setTerm(e.target.value)}
          />
          <select
            aria-label="资料范围"
            value={scope}
            onChange={(e) => {
              setScope(e.target.value);
              setPage(1);
            }}
          >
            <option value="all">全部资料</option>
            <option value="private">我的资料</option>
            <option value="system">公共资料</option>
          </select>
          <button className="button secondary">
            <Search size={16} />
            搜索
          </button>
        </form>
        {error ? (
          <Notice retry={retry}>{error}</Notice>
        ) : !data ? (
          <Loading />
        ) : !data.items.length ? (
          <p className="empty">
            没有找到资料。可以调整筛选条件，或到
            <Link className={s.link} href="/library">
              资料库
            </Link>
            上传文档。
          </p>
        ) : (
          <div className={s.documents}>
            {data.items.map((doc) => {
              const checked = chosen.some((item) => item.id === doc.id);
              const ready = doc.parse_status === "indexed" || doc.parse_status === "completed";
              return (
                <label key={doc.id}>
                  <input
                    type="checkbox"
                    checked={checked}
                    disabled={!ready || (!checked && chosen.length >= 10)}
                    onChange={() =>
                      setChosen(
                        checked
                          ? chosen.filter((item) => item.id !== doc.id)
                          : [...chosen, { id: doc.id, title: doc.title }],
                      )
                    }
                  />
                  <FileText size={17} />
                  <span>{doc.title}</span>
                  <small>
                    {ready
                      ? doc.visibility === "system"
                        ? "公共资料"
                        : "我的资料"
                      : doc.parse_status === "failed"
                        ? "解析失败"
                        : "处理中"}
                  </small>
                </label>
              );
            })}
          </div>
        )}
        {data && data.total > data.page_size && (
          <div className="between">
            <button
              className="button secondary"
              disabled={page === 1}
              onClick={() => setPage(page - 1)}
              aria-label="上一页"
            >
              <ChevronLeft size={16} />
            </button>
            第 {page} / {Math.ceil(data.total / data.page_size)} 页
            <button
              className="button secondary"
              disabled={page * data.page_size >= data.total}
              onClick={() => setPage(page + 1)}
              aria-label="下一页"
            >
              <ChevronRight size={16} />
            </button>
          </div>
        )}
        <div className="between">
          <span className="muted">
            已选 {chosen.length} / 10 份。选定后只检索这些资料，实际引用见回答下方。
          </span>
          <button className="button" onClick={() => onApply(chosen)}>
            确认选择
          </button>
        </div>
      </div>
    </Dialog>
  );
}
