"use client";

import { ChangeEvent, useCallback, useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { BookOpen, ChevronLeft, ChevronRight, FileText, FolderOpen, HardDrive, Plus, Search, Trash2, UploadCloud, X } from "lucide-react";
import { apiRequest } from "@/lib/api";
import { formatBytes } from "@/lib/format";
import type { LibraryDocItem, LibraryDocListResponse, LibraryDocPreview } from "@/lib/types";
import AppSelect from "@/components/ui/AppSelect";
import CircleBadge from "@/components/ui/CircleBadge";
import MarkdownContent from "@/components/ui/MarkdownContent";
import Modal from "@/components/ui/Modal";
import { Button, EmptyState, Spinner, StatusAlert } from "@/components/ui/Primitives";

const FOLDERS = [{ key: "all", label: "全部资料" }, { key: "project", label: "项目文档" }, { key: "interview_exp", label: "面经沉淀" }, { key: "notes", label: "技术笔记" }, { key: "jd", label: "岗位 JD" }, { key: "audio", label: "面试录音" }];
const PAGE_SIZE = 12;
type PreviewResponse = LibraryDocPreview | { document: LibraryDocItem; content: string; chunks: number };

function normalizePreview(payload: PreviewResponse): LibraryDocPreview {
  if ("document" in payload) return { ...payload.document, content: payload.content, chunks: payload.chunks };
  return payload;
}

export default function LibraryPage() {
  const [scope, setScope] = useState<"private" | "system">("private");
  const [folder, setFolder] = useState("all");
  const [query, setQuery] = useState("");
  const [search, setSearch] = useState("");
  const [page, setPage] = useState(1);
  const [result, setResult] = useState<LibraryDocListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [preview, setPreview] = useState<LibraryDocPreview | null>(null);
  const [previewLoading, setPreviewLoading] = useState(false);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadFile, setUploadFile] = useState<File | null>(null);
  const [uploadFolder, setUploadFolder] = useState("project");
  const [notice, setNotice] = useState("");
  const [usedBytes, setUsedBytes] = useState(0);

  const load = useCallback(async () => {
    setLoading(true); setError("");
    try {
      const params = new URLSearchParams({ scope, page: String(page), page_size: String(PAGE_SIZE) });
      if (folder !== "all") params.set("folder", folder);
      if (search.trim()) params.set("q", search.trim());
      const data = await apiRequest<LibraryDocListResponse>(`/library/documents?${params.toString()}`);
      setResult(data);
      if (scope === "private") setUsedBytes(data.items.reduce((sum, item) => sum + item.file_size_bytes, 0));
    } catch (err) { setError(err instanceof Error ? err.message : "资料暂时无法载入"); }
    finally { setLoading(false); }
  }, [folder, page, scope, search]);

  useEffect(() => { void load(); }, [load]);
  const openPreview = useCallback(async (id: string) => {
    setPreviewLoading(true);
    try { setPreview(normalizePreview(await apiRequest<PreviewResponse>(`/library/documents/${id}/preview`))); }
    catch (err) { setError(err instanceof Error ? err.message : "预览载入失败"); }
    finally { setPreviewLoading(false); }
  }, []);
  useEffect(() => {
    const id = new URLSearchParams(window.location.search).get("doc");
    if (id) void openPreview(id);
  }, [openPreview]);
  const totalPages = Math.max(1, Math.ceil((result?.total ?? 0) / PAGE_SIZE));
  const totalDocs = result?.total ?? 0;
  const counts = result?.folder_counts ?? {};
  const countAll = result?.total ?? Object.values(counts).reduce((sum, count) => sum + count, 0);
  const folderOptions = useMemo(() => FOLDERS.filter((item) => item.key !== "all").map((item) => ({ value: item.key, label: item.label })), []);

  async function upload() {
    if (!uploadFile) return;
    setUploading(true); setNotice("");
    const form = new FormData(); form.append("file", uploadFile); form.append("folder", uploadFolder);
    try { await apiRequest("/library/documents", { method: "POST", body: form }); setUploadOpen(false); setUploadFile(null); setNotice("资料已加入解析队列"); await load(); }
    catch (err) { setNotice(err instanceof Error ? err.message : "上传失败，请重试"); }
    finally { setUploading(false); }
  }
  function parseStatus(status: string) { return ({ completed: "已就绪", indexed: "已索引", pending: "处理中", failed: "解析失败" } as Record<string, string>)[status] ?? status; }
  async function remove(doc: LibraryDocItem) {
    if (!window.confirm(`确定删除「${doc.title}」吗？`)) return;
    try { await apiRequest(`/library/documents/${doc.id}`, { method: "DELETE" }); await load(); }
    catch (err) { setError(err instanceof Error ? err.message : "删除失败"); }
  }
  function submitSearch(event: React.FormEvent) { event.preventDefault(); setPage(1); setSearch(query); }
  function onFileChange(event: ChangeEvent<HTMLInputElement>) { setUploadFile(event.target.files?.[0] ?? null); }

  return <div className="flex h-[calc(100vh-96px)] min-h-0 flex-col gap-4 overflow-hidden">
    <header className="flex shrink-0 flex-wrap items-center justify-between gap-3"><div><h1 className="text-2xl font-semibold tracking-tight text-slate-900">资料库</h1><p className="mt-1 text-sm text-slate-500">沉淀项目经验与面试资料，让每次对话都有依据。</p></div><Button variant="brand" onClick={() => setUploadOpen(true)} disabled={scope === "system"}><UploadCloud size={15} />上传资料</Button></header>
    <div className="flex shrink-0 flex-wrap items-center gap-3 rounded-2xl border border-slate-200 bg-white p-3"><div className="flex rounded-xl bg-slate-100 p-1"><button onClick={() => { setScope("private"); setFolder("all"); setPage(1); }} className={`rounded-lg px-4 py-2 text-sm ${scope === "private" ? "bg-white font-medium text-[#0F3D3E] shadow-sm" : "text-slate-500"}`}>我的资料</button><button onClick={() => { setScope("system"); setFolder("all"); setPage(1); }} className={`rounded-lg px-4 py-2 text-sm ${scope === "system" ? "bg-white font-medium text-[#0F3D3E] shadow-sm" : "text-slate-500"}`}>系统知识库</button></div><form onSubmit={submitSearch} className="ml-auto flex min-w-[240px] flex-1 gap-2 sm:max-w-md"><div className="relative min-w-0 flex-1"><Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={15} /><input value={query} onChange={(e) => setQuery(e.target.value)} placeholder="搜索资料标题或内容" className="h-10 w-full rounded-xl border border-slate-200 bg-slate-50 pl-9 pr-3 text-sm outline-none transition focus:border-teal-500 focus:bg-white" /></div><Button variant="secondary" type="submit">搜索</Button></form></div>
    <div className="flex min-h-0 flex-1 gap-4 overflow-hidden"><aside className="flex w-56 shrink-0 flex-col overflow-y-auto rounded-2xl border border-slate-200 bg-white p-3"><p className="px-2 py-2 text-xs font-semibold text-slate-400">资料分类</p><nav className="space-y-1">{FOLDERS.map((item) => { const count = item.key === "all" ? countAll : counts[item.key] ?? 0; return <button key={item.key} onClick={() => { setFolder(item.key); setPage(1); }} className={`flex w-full items-center gap-2 rounded-xl px-2.5 py-2.5 text-left text-sm ${folder === item.key ? "bg-[#eaf3ef] font-medium text-[#0F3D3E]" : "text-slate-600 hover:bg-slate-50"}`}><FolderOpen size={15} /><span className="flex-1">{item.label}</span><CircleBadge value={count} tone={folder === item.key ? "teal" : "slate"} /></button>; })}</nav>{scope === "private" && <div className="mt-auto rounded-xl bg-[#f4f8f6] p-3"><div className="flex items-center gap-2 text-xs font-medium text-[#0F3D3E]"><HardDrive size={14} />存储空间</div><p className="mt-2 text-xs text-slate-600">当前页文件 {formatBytes(usedBytes)}</p><p className="mt-1 text-[10px] text-slate-400">按当前列表统计，支持的文件类型可直接上传</p></div>}</aside>
        <section className="flex min-w-0 flex-1 flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white">{error && <div className="p-4"><StatusAlert>{error}</StatusAlert></div>}{notice && <div className="px-4 pt-3 text-sm text-teal-700">{notice}</div>}<div className="flex shrink-0 items-center justify-between border-b border-slate-100 px-5 py-4"><div><h2 className="text-base font-semibold text-slate-900">{scope === "private" ? "我的资料" : "系统知识库"}</h2><p className="mt-0.5 text-xs text-slate-500">共 {totalDocs} 份资料</p></div>{!loading && totalDocs > 0 && <span className="text-xs text-slate-400">按最近更新排序</span>}</div><div className="min-h-0 flex-1 overflow-y-auto p-4 sm:p-5">{loading ? <div className="flex h-full min-h-48 items-center justify-center"><Spinner label="正在载入资料" /></div> : result?.items.length ? <div className="grid gap-3 sm:grid-cols-2 2xl:grid-cols-3">{result.items.map((doc) => <article key={doc.id} className="group flex min-h-[196px] flex-col rounded-2xl border border-slate-200 p-4 transition hover:border-teal-200 hover:shadow-sm"><div className="flex items-start gap-3"><span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[#edf5f1] text-[#0F3D3E]"><FileText size={18} /></span><div className="min-w-0 flex-1"><h3 className="line-clamp-2 text-sm font-semibold leading-5 text-slate-800" title={doc.title}>{doc.title}</h3><span className="mt-1 inline-flex rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-500">{FOLDERS.find((f) => f.key === doc.folder)?.label ?? doc.folder}</span></div>{scope === "private" && <button onClick={() => void remove(doc)} aria-label={`删除${doc.title}`} className="rounded-lg p-1.5 text-slate-300 opacity-0 transition hover:bg-rose-50 hover:text-rose-600 group-hover:opacity-100"><Trash2 size={15} /></button>}</div><div className="mt-4 flex items-center gap-3 text-xs text-slate-500"><span>{formatBytes(doc.file_size_bytes)}</span><span>·</span><span>{doc.chunk_count} 个片段</span><span className="ml-auto rounded-full bg-emerald-50 px-2 py-1 text-emerald-700">{parseStatus(doc.parse_status)}</span></div><div className="mt-auto flex gap-2 pt-4"><Button variant="secondary" size="sm" className="flex-1" onClick={() => void openPreview(doc.id)}>预览内容</Button><Link href={`/chat?doc=${encodeURIComponent(doc.id)}`} className="inline-flex h-8 flex-1 items-center justify-center gap-1 rounded-lg border border-teal-100 bg-teal-50 px-2 text-xs font-medium text-teal-800 hover:bg-teal-100">引用对话</Link></div></article>)}</div> : <EmptyState title="这里还没有资料" description={scope === "private" ? "上传项目复盘、面经或技术笔记，开始建立自己的知识库。" : "系统知识库暂时没有匹配的内容。"} action={scope === "private" ? <Button variant="brand" onClick={() => setUploadOpen(true)}><Plus size={14} />上传第一份资料</Button> : undefined} />}</div>{totalDocs > PAGE_SIZE && <footer className="flex shrink-0 items-center justify-between border-t border-slate-100 px-5 py-3"><span className="text-xs text-slate-500">第 {page} / {totalPages} 页</span><div className="flex gap-2"><Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}><ChevronLeft size={14} />上一页</Button><Button variant="secondary" size="sm" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>下一页<ChevronRight size={14} /></Button></div></footer>}</section></div>
    <Modal open={uploadOpen} title="上传资料" subtitle="支持常见文档、纯文本与 Markdown 格式" onClose={() => setUploadOpen(false)} footer={<><Button variant="secondary" onClick={() => setUploadOpen(false)}>取消</Button><Button variant="brand" disabled={!uploadFile || uploading} onClick={() => void upload()}>{uploading ? "上传中…" : "开始上传"}</Button></>}><div className="space-y-4"><label className="flex cursor-pointer flex-col items-center rounded-2xl border border-dashed border-slate-300 bg-slate-50 px-5 py-8 text-center hover:border-teal-400"><UploadCloud className="text-teal-700" size={24} /><span className="mt-3 text-sm font-medium text-slate-800">选择一份本地资料</span><span className="mt-1 text-xs text-slate-500">{uploadFile?.name ?? "点击选择文件"}</span><input type="file" className="sr-only" onChange={onFileChange} /></label><div><label className="mb-1.5 block text-xs font-medium text-slate-600">保存到分类</label><AppSelect value={uploadFolder} options={folderOptions} onChange={setUploadFolder} ariaLabel="资料分类" /></div></div></Modal>
    <Modal open={previewLoading || Boolean(preview)} title={preview?.title ?? "资料预览"} subtitle={preview ? `共 ${preview.chunks} 个知识片段` : "正在读取资料内容"} onClose={() => { setPreview(null); const url = new URL(window.location.href); url.searchParams.delete("doc"); window.history.replaceState({}, "", url); }} maxWidthClass="max-w-4xl" footer={<><Link href={preview ? `/chat?doc=${encodeURIComponent(preview.id)}` : "/chat"} className="inline-flex h-9 items-center rounded-lg bg-[#0F3D3E] px-4 text-sm font-medium text-white">引用对话</Link><Button variant="secondary" onClick={() => setPreview(null)}>关闭</Button></>}>{preview ? <MarkdownContent content={preview.content} className="min-h-40" /> : <div className="py-16 text-center text-sm text-slate-500"><Spinner label="正在载入预览" /></div>}</Modal>
  </div>;
}
