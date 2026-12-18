"use client";

import React, { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import {
  ArrowLeft,
  ArrowRight,
  BookOpen,
  FileText,
  FileUp,
  RefreshCw,
  Search,
  Trash2,
} from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import { apiRequest } from "@/lib/api";
import { formatBytes, formatShortDate } from "@/lib/format";
import {
  DeleteDocument,
  ReadDocument,
  Upload,
} from "@/components/library/DocumentDialogs";
import {
  endpoint,
  folders,
  formatFileType,
  message,
  scopes,
  statuses,
  type Catalog,
  type Folder,
  type Hit,
  type Item,
  type Scope,
  type Viewer,
} from "@/components/library/catalog";
import css from "@/components/library/library.module.css";

type Filters = {
  scope: Scope;
  folder: Folder | "";
  status: string;
  query: string;
  page: number;
};
const initial: Filters = {
  scope: "private",
  folder: "",
  status: "",
  query: "",
  page: 1,
};

function catalogPath({ scope, folder, status, query, page }: Filters) {
  const params = new URLSearchParams({
    scope,
    page: String(page),
    page_size: "12",
  });
  if (folder) params.set("folder", folder);
  if (status) params.set("parse_status", status);
  if (query) params.set("q", query);
  return endpoint + "?" + params.toString();
}

// The catalog counts Unicode characters. JS string offsets count UTF-16 code units.
function Excerpt({ hit }: { hit: Hit }) {
  const chars = Array.from(hit.excerpt);
  return (
    <>
      {chars.slice(0, hit.start).join("")}
      <mark>{chars.slice(hit.start, hit.end).join("")}</mark>
      {chars.slice(hit.end).join("")}
    </>
  );
}

function DocumentRow({
  item,
  open,
  remove,
}: {
  item: Item;
  open: (viewer: Viewer) => void;
  remove: () => void;
}) {
  const { id, title, match } = item;
  const shared = item.visibility === "system";
  return (
    <li className={css.record}>
      <span className={css.icon} data-shared={shared}>
        {shared ? <BookOpen size={22} /> : <FileText size={22} />}
      </span>
      <div className={css.details}>
        <button
          className={css.name}
          aria-label={"预览 " + title}
          onClick={() => open({ id, title })}
        >
          {match?.field === "title" ? <Excerpt hit={match} /> : title}
        </button>
        <p className="muted">
          {shared ? "系统" : "个人"} · {folders[item.folder]} ·{" "}
          {formatFileType(item.file_type)} · {formatBytes(item.file_size_bytes)}{" "}
          · {formatShortDate(item.updated_at)}
        </p>
        {match && match.field !== "title" && (
          <button
            className={css.hit}
            onClick={() =>
              open({ id, title, chunk: match.chunk_id ?? undefined })
            }
          >
            <span className="eyebrow">
              {match.field === "heading" ? "小节" : "正文"}
              {match.chunk_index != null
                ? " · 片段 " + (match.chunk_index + 1)
                : ""}
            </span>
            <Excerpt hit={match} />
          </button>
        )}
      </div>
      <div className={css.state}>
        <span data-state={item.parse_status}>
          {statuses[item.parse_status]}
        </span>
        <span className="muted">
          {item.parse_status === "failed"
            ? "请核对原文件"
            : item.chunk_count + " 个片段"}
        </span>
      </div>
      {!shared && (
        <button
          className={"icon-button " + css.remove}
          aria-label={"删除 " + title}
          title="删除资料"
          onClick={remove}
        >
          <Trash2 size={16} />
        </button>
      )}
    </li>
  );
}

export default function LibraryPage() {
  return (
    <Suspense fallback={<Loading />}>
      <Library />
    </Suspense>
  );
}

function Library() {
  const router = useRouter();
  const params = useSearchParams();
  const docId = params.get("document_id");
  const chunk = params.get("chunk_id");
  const [filters, setFilters] = useState<Filters>(initial);
  const [draft, setDraft] = useState("");
  const [data, setData] = useState<Catalog>();
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const [revision, refresh] = useState(0);
  const [upload, setUpload] = useState(false);
  const [remove, setRemove] = useState<Item>();
  const [viewer, open] = useState<Viewer>();
  const [notice, setNotice] = useState("");
  const path = catalogPath(filters);

  useEffect(() => {
    if (docId) open({ id: docId, chunk: chunk || undefined });
  }, [docId, chunk]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    apiRequest<Catalog>(path, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        const last = Math.max(1, Math.ceil(result.total / result.page_size));
        if (result.page > last) {
          setFilters((old) => ({ ...old, page: last }));
          return;
        }
        setData(result);
      })
      .catch((e) => {
        if (!controller.signal.aborted) setError(message(e));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [path, revision]);

  useEffect(() => {
    if (
      loading ||
      error ||
      !data?.items.some((item) => item.parse_status === "pending")
    )
      return;
    const timer = setTimeout(() => refresh((n) => n + 1), 5000);
    return () => clearTimeout(timer);
  }, [data, error, loading]);

  function change(next: Partial<Filters>, confirmation = "") {
    const updated = { ...filters, page: 1, ...next };
    setNotice(confirmation);
    setError("");
    setData(undefined);
    setLoading(true);
    setFilters(updated);
    refresh((n) => n + 1);
  }
  function reset(scope: Scope = filters.scope, confirmation = "") {
    setDraft("");
    change({ ...initial, scope }, confirmation);
  }
  const pages = data ? Math.ceil(data.total / data.page_size) : 0;
  const hasFilters = !!(filters.query || filters.folder || filters.status);
  return (
    <div className="page">
      <header className="heading">
        <div>
          <h1>资料库</h1>
          <p>查找项目笔记、面经和岗位要求，打开片段核对原文。</p>
        </div>
        <button className="button" onClick={() => setUpload(true)}>
          <FileUp size={17} />
          上传资料
        </button>
      </header>
      <section className={"panel stack " + css.catalog} aria-label="资料目录">
        <div className="between">
          <div role="group" aria-label="资料来源" className={css.sources}>
            {Object.entries(scopes).map(([id, name]) => (
              <button
                key={id}
                aria-pressed={filters.scope === id}
                onClick={() => change({ scope: id as Scope })}
              >
                {name}
              </button>
            ))}
          </div>
          <button
            className="button ghost"
            disabled={loading}
            onClick={() => refresh((n) => n + 1)}
          >
            <RefreshCw size={15} />
            刷新状态
          </button>
        </div>
        <div className={css.toolbar}>
          <form
            role="search"
            className={css.search}
            onSubmit={(e) => {
              e.preventDefault();
              change({ query: draft.trim() });
            }}
          >
            <input
              type="search"
              aria-label="搜索资料"
              maxLength={256}
              value={draft}
              placeholder="搜索标题、小节或正文"
              onChange={(e) => {
                setDraft(e.target.value);
                if (!e.target.value && filters.query) change({ query: "" });
              }}
            />
            <button className="button">
              <Search size={16} />
              搜索
            </button>
          </form>
          <select
            value={filters.status}
            aria-label="解析状态"
            onChange={(e) => change({ status: e.target.value })}
          >
            <option value="">全部状态</option>
            {Object.entries(statuses).map(([id, label]) => (
              <option key={id} value={id}>
                {label}
              </option>
            ))}
          </select>
        </div>
        <div role="group" aria-label="文件夹" className={css.folders}>
          <button
            aria-pressed={!filters.folder}
            onClick={() => change({ folder: "" })}
          >
            全部资料
          </button>
          {(Object.keys(folders) as Folder[]).map((id) => (
            <button
              key={id}
              aria-pressed={filters.folder === id}
              onClick={() => change({ folder: id })}
            >
              {folders[id]}
              {data?.folder_counts && (
                <small> {data.folder_counts[id] ?? 0}</small>
              )}
            </button>
          ))}
        </div>
        {notice && (
          <p className={"eyebrow " + css.wrap} role="status">
            {notice}
          </p>
        )}
        {error && <Notice retry={() => refresh((n) => n + 1)}>{error}</Notice>}
        {loading && !data && <Loading />}
        {data && (
          <div aria-busy={loading}>
            <div className={"between " + css.caption}>
              <p className="muted" role="status">
                {filters.query && "“" + filters.query + "” · "}共 {data.total}{" "}
                份资料
              </p>
              {hasFilters && <button onClick={() => reset()}>清除筛选</button>}
            </div>
            {data.items.length ? (
              <ul>
                {data.items.map((item) => (
                  <DocumentRow
                    key={item.id}
                    item={item}
                    open={open}
                    remove={() => setRemove(item)}
                  />
                ))}
              </ul>
            ) : (
              <div className="empty">
                <BookOpen size={28} className={css.emptyIcon} />
                <p>
                  {hasFilters
                    ? "没有匹配的资料，请调整关键词或筛选条件。"
                    : filters.scope === "private"
                      ? "上传第一份资料，解析完成后即可搜索正文。"
                      : "这里暂时没有资料。"}
                </p>
              </div>
            )}
            {pages > 1 && (
              <nav aria-label="资料分页" className={css.pages}>
                <button
                  className="icon-button"
                  aria-label="上一页"
                  disabled={data.page === 1}
                  onClick={() => change({ page: data.page - 1 })}
                >
                  <ArrowLeft size={17} />
                </button>
                <span>
                  第 {data.page} / {pages} 页
                </span>
                <button
                  className="icon-button"
                  aria-label="下一页"
                  disabled={data.page >= pages}
                  onClick={() => change({ page: data.page + 1 })}
                >
                  <ArrowRight size={17} />
                </button>
              </nav>
            )}
          </div>
        )}
      </section>
      {upload && (
        <Upload
          initial={filters.folder || "notes"}
          onClose={() => setUpload(false)}
          done={(item) => {
            setUpload(false);
            reset(
              "private",
              "已上传「" + item.title + "」。解析状态会自动刷新。",
            );
          }}
        />
      )}
      {remove && (
        <DeleteDocument
          item={remove}
          onClose={() => setRemove(undefined)}
          done={() => {
            setRemove(undefined);
            change(
              {
                page:
                  data?.items.length === 1
                    ? Math.max(1, filters.page - 1)
                    : filters.page,
              },
              "已删除「" + remove.title + "」。",
            );
          }}
        />
      )}
      {viewer && (
        <ReadDocument
          key={viewer.id + ":" + viewer.chunk}
          viewer={viewer}
          onClose={() => {
            open(undefined);
            if (docId) router.replace("/library", { scroll: false });
          }}
        />
      )}
    </div>
  );
}
