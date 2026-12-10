"use client";

import {
  BookOpen,
  Check,
  ChevronRight,
  FileText,
  FolderOpen,
  Grid2X2,
  HardDrive,
  LoaderCircle,
  MessageCircle,
  Search,
  Trash2,
  Upload,
  X,
} from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import React, { useCallback, useEffect, useRef, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import MarkdownContent from "@/components/shared/MarkdownContent";

interface LibraryDocument {
  id: string;
  folder: string;
  title: string;
  file_type: string;
  file_size_bytes: number;
  parse_status: "pending" | "indexed" | "completed" | "failed";
  chunk_count: number;
  created_at: string;
  updated_at: string;
  visibility?: "private" | "system";
}

interface PreviewData {
  document: LibraryDocument;
  content: string;
  chunks: number;
}

const FOLDERS = [
  { id: "all", label: "全部资料" },
  { id: "project", label: "项目文档" },
  { id: "interview_exp", label: "面经沉淀" },
  { id: "notes", label: "技术笔记" },
  { id: "jd", label: "岗位 JD" },
  { id: "audio", label: "面试录音" },
] as const;

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function statusLabel(status: LibraryDocument["parse_status"], count: number): string {
  if (status === "failed") return "索引失败";
  if (status === "pending") return "索引中";
  return `已索引 · ${count} 片段`;
}

export default function LibraryPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const documentParam = searchParams.get("doc");
  const fileInput = useRef<HTMLInputElement>(null);
  const [token, setToken] = useState<string | null>(null);
  const [documents, setDocuments] = useState<LibraryDocument[]>([]);
  const [folder, setFolder] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [scope, setScope] = useState<"private" | "system">("private");
  const [page, setPage] = useState(1);
  const [total, setTotal] = useState(0);
  const [folderCounts, setFolderCounts] = useState<Record<string, number>>({});
  const [view, setView] = useState<"grid" | "list">("grid");
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [preview, setPreview] = useState<PreviewData | null>(null);
  const [pendingDelete, setPendingDelete] = useState<LibraryDocument | null>(null);
  const [error, setError] = useState<string | null>(null);

  const pageSize = scope === "system" ? 24 : 100;

  const loadDocuments = useCallback(async (accessToken: string) => {
    setLoading(true);
    try {
      const params = new URLSearchParams({ page: String(page), page_size: String(pageSize) });
      if (scope !== "private") params.set("scope", scope);
      if (folder !== "all") params.set("folder", folder);
      if (query.trim()) params.set("q", query.trim());
      const result = await apiRequest<{ items: LibraryDocument[]; total?: number; folder_counts?: Record<string, number> }>(
        `/library/documents?${params.toString()}`,
        { accessToken },
      );
      setDocuments(result.items);
      setFolderCounts(result.folder_counts ?? {});
      setTotal(result.total ?? Object.values(result.folder_counts ?? {}).reduce((sum, value) => sum + value, 0));
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "资料列表暂时无法读取，请稍后重试");
    } finally {
      setLoading(false);
    }
  }, [folder, page, pageSize, query, scope]);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      setLoading(false);
      return;
    }
    setToken(session.access_token);
  }, [router]);

  useEffect(() => {
    if (token) void loadDocuments(token);
  }, [loadDocuments, token]);

  const visibleDocuments = documents;
  const usedBytes = documents.reduce((total, item) => total + item.file_size_bytes, 0);
  const usagePercent = Math.min(100, Math.round((usedBytes / (500 * 1024 * 1024)) * 100));

  async function uploadFile(file: File | undefined) {
    if (!token || !file || uploading) return;
    setUploading(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      form.append("folder", folder === "all" ? "notes" : folder);
      await apiRequest("/library/documents", {
        method: "POST",
        accessToken: token,
        body: form,
      });
      await loadDocuments(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "资料上传失败，请检查文件后重试");
    } finally {
      setUploading(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  }

  async function openPreview(document: LibraryDocument) {
    if (!token) return;
    try {
      setPreview(await apiRequest<PreviewData>(`/library/documents/${document.id}/preview`, {
        accessToken: token,
      }));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "资料预览读取失败");
    }
  }

  const openedUrlDocument = useRef<string | null>(null);
  useEffect(() => {
    if (!token || !documentParam || openedUrlDocument.current === documentParam) return;
    const selected = documents.find((item) => item.id === documentParam);
    if (selected) {
      openedUrlDocument.current = documentParam;
      void openPreview(selected);
      return;
    }
    openedUrlDocument.current = documentParam;
    void apiRequest<PreviewData>(`/library/documents/${encodeURIComponent(documentParam)}/preview`, { accessToken: token })
      .then(setPreview)
      .catch((cause) => setError(cause instanceof ApiError ? cause.message : "资料预览读取失败"));
  }, [documents, documentParam, token]);

  async function deleteDocument() {
    if (!token || !pendingDelete || deleting) return;
    setDeleting(true);
    try {
      await apiRequest(`/library/documents/${pendingDelete.id}`, {
        method: "DELETE",
        accessToken: token,
      });
      setDocuments((current) => current.filter((item) => item.id !== pendingDelete.id));
      setPendingDelete(null);
      setPreview(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "资料删除失败，请稍后重试");
    } finally {
      setDeleting(false);
    }
  }

  function openChat(document: LibraryDocument) {
    const id = encodeURIComponent(document.id);
    router.push(scope === "system" || document.visibility === "system"
      ? `/chat?doc=${id}&doc_id=${id}`
      : `/chat?doc_id=${id}`);
  }

  return (
    <div className="career-page library-page">
      {error && <p className="career-error" role="alert">{error}</p>}

      <div className="library-layout">
        <aside className="library-sidebar">
          <div className="library-folder-heading"><FolderOpen size={15} /><span>资料夹</span></div>
          <nav aria-label="资料夹" className="library-folder-nav">
            {FOLDERS.map((item) => {
              const count = item.id === "all"
                ? (folderCounts.all ?? (Object.keys(folderCounts).length ? Object.values(folderCounts).reduce((sum, value) => sum + value, 0) : total))
                : (folderCounts[item.id] ?? documents.filter((document) => document.folder === item.id).length);
              return (
                <button
                  aria-current={folder === item.id ? "page" : undefined}
                  className={folder === item.id ? "library-folder is-active" : "library-folder"}
                  key={item.id}
                  onClick={() => { setFolder(item.id); setPage(1); }}
                  type="button"
                >
                  <span>{item.label}</span><small>{count}</small>
                </button>
              );
            })}
          </nav>
          {scope !== "system" && <section aria-label="存储空间" className="library-storage-card">
            <div><HardDrive size={14} /><span>存储空间</span></div>
            <div aria-label={`${usagePercent}% 已使用`} className="library-storage-track" role="progressbar" aria-valuenow={usagePercent} aria-valuemin={0} aria-valuemax={100}>
              <span style={{ width: `${usagePercent}%` }} />
            </div>
            <p>{formatBytes(usedBytes)} <span>/ 500 MB</span></p>
          </section>}
        </aside>

        <div className="library-main">
          <div className="library-toolbar">
            <div>
              <h2>{FOLDERS.find((item) => item.id === folder)?.label ?? "全部资料"} <span>{total}</span></h2>
            </div>
            <div className="library-toolbar-actions">
              <div aria-label="资料范围" className="lib-scope-switcher">
                <button aria-pressed={scope === "private"} className={scope === "private" ? "is-active" : ""} onClick={() => { setScope("private"); setPage(1); }} type="button">我的资料</button>
                <button aria-pressed={scope === "system"} className={scope === "system" ? "is-active" : ""} onClick={() => { setScope("system"); setPage(1); }} type="button">系统知识库</button>
              </div>
              <label className="career-search">
                <Search size={14} />
                <input
                  aria-label="搜索资料"
                  onChange={(event) => { setQuery(event.target.value); setPage(1); }}
                  placeholder="搜索资料名称"
                  value={query}
                />
              </label>
              <div aria-label="资料视图" className="library-view-toggle">
                <button aria-label="卡片视图" aria-pressed={view === "grid"} onClick={() => setView("grid")} type="button"><Grid2X2 size={14} /></button>
                <button aria-label="列表视图" aria-pressed={view === "list"} onClick={() => setView("list")} type="button"><FolderOpen size={14} /></button>
              </div>
              <button
                className="button button-primary"
                disabled={uploading}
                onClick={() => fileInput.current?.click()}
                type="button"
              >
                {uploading ? <LoaderCircle className="career-spinner" size={15} /> : <Upload size={15} />}
                {uploading ? "正在上传" : "上传资料"}
              </button>
              <input
                accept=".pdf,.docx,.md,.markdown,.txt"
                aria-label="选择资料文件"
                className="library-file-input"
                onChange={(event) => void uploadFile(event.currentTarget.files?.[0])}
                ref={fileInput}
                type="file"
              />
            </div>
          </div>

          {loading ? (
            <div className="career-loading" role="status"><LoaderCircle className="career-spinner" size={16} />正在整理你的资料…</div>
          ) : visibleDocuments.length ? (
            <section aria-label="资料列表" className={`${view === "grid" ? "library-documents is-grid" : "library-documents is-list"} lib-scope-documents`}>
              {visibleDocuments.map((document) => {
                const indexed = document.parse_status === "indexed" || document.parse_status === "completed";
                const failed = document.parse_status === "failed";
                const systemDocument = scope === "system" || document.visibility === "system";
                return (
                  <article className="library-doc-card" key={document.id}>
                    <div className="library-doc-card-top">
                      <span className="library-doc-icon"><FileText size={18} /></span>
                      <div style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
                        {systemDocument && <span className="lib-scope-system-badge">系统库</span>}
                        <span className={`library-status ${failed ? "is-failed" : indexed ? "is-indexed" : "is-pending"}`}>
                          {indexed && <Check size={11} />}{statusLabel(document.parse_status, document.chunk_count)}
                        </span>
                      </div>
                    </div>
                    <h3 title={document.title}>{document.title}</h3>
                    <p className="library-doc-meta">
                      {FOLDERS.find((item) => item.id === document.folder)?.label ?? document.folder}
                      <span>·</span>{formatBytes(document.file_size_bytes)}
                    </p>
                    <div className="library-doc-actions">
                      <button disabled={!indexed} onClick={() => void openPreview(document)} type="button"><FileText size={13} />预览内容</button>
                      <button disabled={!indexed} onClick={() => openChat(document)} type="button"><MessageCircle size={13} />引用对话</button>
                      {!systemDocument && <button aria-label={`删除 ${document.title}`} className="library-delete-button" onClick={() => setPendingDelete(document)} type="button"><Trash2 size={13} /></button>}
                    </div>
                  </article>
                );
              })}
            </section>
          ) : (
            <section className="career-empty library-empty">
              <span><BookOpen size={20} /></span>
              <h3>{query ? "没有找到匹配资料" : "你的知识库还空着"}</h3>
              <p>上传 PDF、Word、Markdown 或 TXT，LockOffer 会自动切片并建立私有索引。</p>
              {!query && <button className="button button-secondary" onClick={() => fileInput.current?.click()} type="button"><Upload size={14} />添加第一份资料</button>}
            </section>
          )}
          {!loading && total > pageSize && <nav aria-label="资料分页" className="lib-scope-pagination">
            <button disabled={page <= 1} onClick={() => setPage((current) => Math.max(1, current - 1))} type="button">上一页</button>
            <span>第 {page}/{Math.ceil(total / pageSize)} 页</span>
            <button disabled={page >= Math.ceil(total / pageSize)} onClick={() => setPage((current) => Math.min(Math.ceil(total / pageSize), current + 1))} type="button">下一页</button>
          </nav>}
        </div>
      </div>

      {preview && (
        <div className="career-modal-backdrop" onMouseDown={() => setPreview(null)}>
          <section aria-label="资料内容预览" aria-modal="true" className="library-preview-dialog" onMouseDown={(event) => event.stopPropagation()} role="dialog">
            <header><div><span className="lib-preview-meta">共 {preview.chunks} 个知识片段</span><h2>{preview.document.title}</h2></div><button aria-label="关闭预览" onClick={() => setPreview(null)} type="button"><X size={17} /></button></header>
            <div className="library-preview-body"><MarkdownContent content={preview.content || "资料仍在索引中，完成后即可预览。"} /></div>
            <footer><button className="button button-secondary" onClick={() => setPreview(null)} type="button">关闭</button><button className="button button-primary" onClick={() => openChat(preview.document)} type="button"><MessageCircle size={14} />引用到 AI 搭档<ChevronRight size={14} /></button></footer>
          </section>
        </div>
      )}

      {pendingDelete && (
        <div className="career-modal-backdrop" onMouseDown={() => !deleting && setPendingDelete(null)}>
          <section aria-label="删除资料确认" aria-modal="true" className="career-modal library-delete-dialog" onMouseDown={(event) => event.stopPropagation()} role="dialog">
            <button aria-label="关闭删除确认" className="career-modal-close" onClick={() => setPendingDelete(null)} type="button"><X size={16} /></button>
            <span className="library-delete-mark"><Trash2 size={18} /></span>
            <h2>删除这份资料？</h2><p>“{pendingDelete.title}”及其切片和检索向量都会一并清理。</p>
            <div className="career-modal-actions"><button className="button button-secondary" disabled={deleting} onClick={() => setPendingDelete(null)} type="button">保留资料</button><button className="button button-danger" disabled={deleting} onClick={() => void deleteDocument()} type="button">{deleting ? "正在删除" : "确认删除"}</button></div>
          </section>
        </div>
      )}
    </div>
  );
}
