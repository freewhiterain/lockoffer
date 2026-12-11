"use client";

import { FormEvent, KeyboardEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { BookOpen, Check, ChevronDown, FileText, MessageCircle, Plus, Search, Send, Sparkles, X } from "lucide-react";
import { apiRequest, apiStreamSse } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import type { ApplicationBoard, ChatCitation, ChatMessage, ChatThread, LibraryDocItem, LibraryDocListResponse, LibraryDocPreview, ModelSettingsResponse } from "@/lib/types";
import AppSelect from "@/components/ui/AppSelect";
import MarkdownContent from "@/components/ui/MarkdownContent";
import Modal from "@/components/ui/Modal";
import { Button, EmptyState, StatusAlert } from "@/components/ui/Primitives";

type StreamPayload = { content?: string; delta?: string; citation?: ChatCitation; citations?: ChatCitation[]; message?: string; title?: string; thread_title?: string };
type PreviewResponse = LibraryDocPreview | { document: LibraryDocItem; content: string; chunks: number };
function normalizePreview(payload: PreviewResponse): LibraryDocPreview {
  if ("document" in payload) return { ...payload.document, content: payload.content, chunks: payload.chunks };
  return payload;
}
const suggestions = ["结合我的经历，帮我准备一段有说服力的自我介绍", "这份资料里的项目，面试官可能会追问什么？", "帮我梳理最近最需要补强的技术能力"];

export default function ChatPage() {
  const searchParams = useSearchParams();
  const initialDoc = searchParams.get("doc") ?? searchParams.get("doc_id");
  const [threads, setThreads] = useState<ChatThread[]>([]);
  const [activeId, setActiveId] = useState("");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [threadQuery, setThreadQuery] = useState("");
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const [applications, setApplications] = useState<Array<{ id: string; label: string }>>([]);
  const [applicationId, setApplicationId] = useState("");
  const [docs, setDocs] = useState<LibraryDocItem[]>([]);
  const [linkedDocs, setLinkedDocs] = useState<LibraryDocItem[]>([]);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [docQuery, setDocQuery] = useState("");
  const [autoRetrieve, setAutoRetrieve] = useState(true);
  const [depth, setDepth] = useState<"fast" | "strong">("fast");
  const [models, setModels] = useState<ModelSettingsResponse | null>(null);
  const [profileId, setProfileId] = useState("");
  const [citation, setCitation] = useState<ChatCitation | null>(null);
  const [citationPreview, setCitationPreview] = useState<LibraryDocPreview | null>(null);
  const [userName, setUserName] = useState("我");
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const activeThread = threads.find((thread) => thread.id === activeId);
  const filteredThreads = useMemo(() => threads.filter((thread) => thread.title.toLowerCase().includes(threadQuery.toLowerCase())), [threads, threadQuery]);
  const filteredDocs = useMemo(() => docs.filter((doc) => doc.title.toLowerCase().includes(docQuery.toLowerCase())), [docs, docQuery]);

  const loadThreads = useCallback(async () => {
    try { const list = await apiRequest<ChatThread[]>("/chat/threads"); setThreads(list); if (!activeId && list[0]) setActiveId(list[0].id); }
    catch (err) { setError(err instanceof Error ? err.message : "对话列表载入失败"); }
  }, [activeId]);
  const loadDocs = useCallback(async () => {
    try { const [priv, system] = await Promise.all([apiRequest<LibraryDocListResponse>("/library/documents?scope=private&page=1&page_size=100"), apiRequest<LibraryDocListResponse>("/library/documents?scope=system&page=1&page_size=100").catch(() => ({ items: [], total: 0, page: 1, page_size: 100 }))]); setDocs([...priv.items, ...system.items]); }
    catch { /* The chat remains usable without the document picker. */ }
  }, []);
  useEffect(() => {
    setUserName(loadAuthSession()?.user.name || "我");
    void loadThreads(); void loadDocs();
    apiRequest<ApplicationBoard>("/applications/board").then((board) => { const items = board.columns.flatMap((column) => column.items.map((item) => ({ id: item.id, label: `${item.company} · ${item.title}` }))); setApplications(items); }).catch(() => {});
    apiRequest<ModelSettingsResponse>("/settings/models").then(setModels).catch(() => {});
  }, [loadThreads, loadDocs]);
  useEffect(() => {
    if (!activeId) { setMessages([]); return; }
    let live = true;
    apiRequest<{ items: ChatMessage[] }>(`/chat/threads/${activeId}/messages`).then((data) => { if (live) setMessages(data.items ?? []); }).catch((err: unknown) => { if (live) setError(err instanceof Error ? err.message : "消息载入失败"); });
    return () => { live = false; };
  }, [activeId]);
  useEffect(() => { bottomRef.current?.scrollIntoView({ behavior: "smooth" }); }, [messages]);
  useEffect(() => {
    if (!initialDoc) return;
    const found = docs.find((doc) => doc.id === initialDoc);
    if (found) { setLinkedDocs((current) => current.some((doc) => doc.id === found.id) ? current : [...current, found]); return; }
    apiRequest<PreviewResponse>(`/library/documents/${initialDoc}/preview`).then((payload) => { const preview = normalizePreview(payload); setLinkedDocs((current) => current.some((doc) => doc.id === preview.id) ? current : [...current, { id: preview.id, visibility: preview.visibility ?? "private", folder: preview.folder, title: preview.title, file_type: "", file_size_bytes: 0, parse_status: "completed", chunk_count: preview.chunks, created_at: "", updated_at: "" }]); }).catch(() => {});
  }, [initialDoc, docs]);

  async function newThread() {
    try { const thread = await apiRequest<ChatThread>("/chat/threads", { method: "POST", body: JSON.stringify({ title: "新对话", context_application_id: null }) }); setThreads((current) => [thread, ...current]); setActiveId(thread.id); setMessages([]); }
    catch (err) { setError(err instanceof Error ? err.message : "无法创建新对话"); }
  }
  async function sendMessage(event?: FormEvent) {
    event?.preventDefault(); const content = text.trim(); if (!content || sending) return;
    setError(""); setSending(true); setText("");
    let threadId = activeId;
    try {
      if (!threadId) { const thread = await apiRequest<ChatThread>("/chat/threads", { method: "POST", body: JSON.stringify({ title: content.slice(0, 28), context_application_id: applicationId || null }) }); threadId = thread.id; setActiveId(threadId); setThreads((current) => [thread, ...current]); }
      const now = new Date().toISOString();
      const userMessage: ChatMessage = { id: `local-user-${Date.now()}`, role: "user", content, referenced_doc_ids: linkedDocs.map((doc) => doc.id), citations_json: [], created_at: now };
      const assistantId = `local-assistant-${Date.now()}`;
      setMessages((current) => [...current, userMessage, { id: assistantId, role: "assistant", content: "", citations_json: [], created_at: now }]);
      const newTitle = content.length > 28 ? `${content.slice(0, 28)}…` : content;
      setThreads((current) => current.map((thread) => thread.id === threadId && (thread.title === "新对话" || thread.title === "New chat") ? { ...thread, title: newTitle } : thread));
      let collected: ChatCitation[] = [];
      await apiStreamSse(`/chat/threads/${threadId}/messages`, { content, model: depth, referenced_doc_ids: linkedDocs.map((doc) => doc.id), auto_retrieve: autoRetrieve, profile_id: profileId || undefined }, ({ event, data }) => {
        const payload = (typeof data === "object" && data ? data : { content: String(data) }) as StreamPayload;
        if (event === "delta") { const delta = payload.delta ?? payload.content ?? ""; setMessages((current) => current.map((msg) => msg.id === assistantId ? { ...msg, content: msg.content + delta } : msg)); }
        else if (event === "citation") { const item = payload.citation ?? (data as ChatCitation); if (item?.doc_id) { collected = [...collected, item]; setMessages((current) => current.map((msg) => msg.id === assistantId ? { ...msg, citations_json: [...(msg.citations_json ?? []), item] } : msg)); } }
        else if (event === "done") { const finalContent = payload.content; setMessages((current) => current.map((msg) => msg.id === assistantId ? { ...msg, content: finalContent || msg.content, citations_json: payload.citations ?? collected } : msg)); if (payload.thread_title || payload.title) setThreads((current) => current.map((t) => t.id === threadId ? { ...t, title: payload.thread_title ?? payload.title ?? t.title } : t)); }
        else if (event === "error") setError(payload.message ?? "生成遇到问题，请重试");
      });
      void loadThreads();
    } catch (err) { setError(err instanceof Error ? err.message : "消息发送失败"); setText(content); }
    finally { setSending(false); inputRef.current?.focus(); }
  }
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) { if (event.key === "Enter" && !event.shiftKey) { event.preventDefault(); void sendMessage(); } }
  async function openCitation(item: ChatCitation) { setCitation(item); setCitationPreview(null); try { setCitationPreview(normalizePreview(await apiRequest<PreviewResponse>(`/library/documents/${item.doc_id}/preview`))); } catch { /* Citation snippet remains available. */ } }

  return <div className="flex h-[calc(100vh-96px)] min-h-0 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-sm shadow-slate-900/[.02]">
    <aside className="flex w-64 shrink-0 flex-col border-r border-slate-200 bg-[#fbfcfb]"><div className="flex items-center justify-between px-4 py-4"><div><h1 className="text-base font-semibold text-slate-900">求职搭档</h1><p className="mt-0.5 text-xs text-slate-500">你的经历与知识，随时可问</p></div><button onClick={() => void newThread()} aria-label="新建对话" className="flex h-9 w-9 items-center justify-center rounded-xl bg-[#0F3D3E] text-white hover:bg-teal-800"><Plus size={17} /></button></div><div className="px-3 pb-3"><div className="relative"><Search className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" size={14} /><input value={threadQuery} onChange={(e) => setThreadQuery(e.target.value)} placeholder="搜索对话" className="h-9 w-full rounded-xl border border-slate-200 bg-white pl-9 pr-3 text-xs outline-none focus:border-teal-500" /></div></div><div className="min-h-0 flex-1 space-y-1 overflow-y-auto px-2 pb-3">{filteredThreads.map((thread) => <button key={thread.id} onClick={() => setActiveId(thread.id)} className={`w-full rounded-xl px-3 py-3 text-left ${activeId === thread.id ? "bg-[#eaf3ef]" : "hover:bg-slate-100"}`}><span className="flex items-center gap-2"><MessageCircle size={14} className={activeId === thread.id ? "text-teal-700" : "text-slate-400"} /><span className="truncate text-sm font-medium text-slate-700">{thread.title}</span></span><span className="mt-1.5 block pl-6 text-[10px] text-slate-400">{new Intl.DateTimeFormat("zh-CN", { month: "numeric", day: "numeric" }).format(new Date(thread.updated_at))}</span></button>)}{!filteredThreads.length && <p className="px-3 py-6 text-center text-xs text-slate-400">暂无匹配的对话</p>}</div><div className="border-t border-slate-200 p-3"><Link href="/library" className="flex items-center gap-2 rounded-xl px-3 py-2.5 text-xs text-slate-600 hover:bg-slate-100"><BookOpen size={14} />浏览资料库</Link></div></aside>
    <section className="flex min-w-0 flex-1 flex-col"><header className="flex shrink-0 items-center justify-between gap-4 border-b border-slate-100 px-5 py-3"><div className="min-w-0"><h2 className="truncate text-sm font-semibold text-slate-900">{activeThread?.title ?? "新的对话"}</h2><p className="mt-0.5 text-xs text-slate-400">结合资料与长期记忆，给你更贴近经历的建议</p></div><div className="flex w-52 shrink-0 items-center gap-2"><span className="whitespace-nowrap text-xs text-slate-400">关联投递</span><AppSelect value={applicationId} options={[{ value: "", label: "不关联" }, ...applications.map((app) => ({ value: app.id, label: app.label }))]} onChange={setApplicationId} ariaLabel="关联投递" size="sm" /></div></header>
      <div className="flex-1 min-h-0 space-y-5 overflow-y-auto px-5 py-5">{error && <StatusAlert>{error}</StatusAlert>}{messages.length ? messages.map((msg) => msg.role === "user" ? <div key={msg.id} className="ml-auto flex max-w-[78%] flex-row-reverse items-start gap-3"><span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-sky-100 text-sm font-semibold text-sky-800">{userName.slice(0, 1)}</span><div className="min-w-0"><div className="mb-1.5 text-right text-xs font-medium text-slate-500">{userName}</div><div className="rounded-2xl rounded-tr-sm border border-teal-200/70 bg-teal-50 px-4 py-2.5 text-sm leading-6 text-slate-800">{msg.content}</div></div></div> : <div key={msg.id} className="flex max-w-[90%] items-start gap-3"><span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-[#0F3D3E] text-white"><Sparkles size={15} /></span><div className="min-w-0 flex-1"><div className="mb-1.5 text-xs font-medium text-[#0F3D3E]">LockOffer AI 搭档</div><div className="rounded-2xl rounded-tl-sm border border-slate-200 bg-white px-4 py-3 text-sm leading-6 text-slate-700"><MarkdownContent content={msg.content || (sending ? "正在思考…" : "")} />{(msg.citations_json ?? []).length > 0 && <div className="mt-3 flex flex-wrap gap-2">{msg.citations_json?.map((item, index) => <button key={`${item.doc_id}-${index}`} onClick={() => void openCitation(item)} className="inline-flex items-center gap-1.5 rounded-full border border-teal-100 bg-teal-50 px-2.5 py-1 text-xs text-teal-800 hover:bg-teal-100"><BookOpen size={12} />{item.doc_title ?? item.title ?? `资料 ${index + 1}`}</button>)}</div>}</div></div></div>) : <div className="flex h-full min-h-[320px] flex-col items-center justify-center"><span className="flex h-14 w-14 items-center justify-center rounded-2xl bg-[#eaf3ef] text-[#0F3D3E]"><Sparkles size={23} /></span><h3 className="mt-4 text-lg font-semibold text-slate-900">你好，想从哪里开始？</h3><p className="mt-1 text-sm text-slate-500">我会结合你的资料与练习记录，一起准备每一步。</p><div className="mt-6 flex max-w-2xl flex-wrap justify-center gap-2">{suggestions.map((prompt) => <button key={prompt} onClick={() => { setText(prompt); inputRef.current?.focus(); }} className="rounded-full border border-slate-200 bg-white px-3.5 py-2 text-xs text-slate-600 hover:border-teal-300 hover:text-teal-800">{prompt}</button>)}</div></div>}<div ref={bottomRef} /></div>
      <form onSubmit={(event) => void sendMessage(event)} className="shrink-0 border-t border-slate-100 bg-white p-3.5"><div className="mb-2 flex flex-wrap items-center gap-2">{linkedDocs.map((doc) => <span key={doc.id} className="inline-flex max-w-[220px] items-center gap-1.5 rounded-full bg-teal-50 px-2.5 py-1 text-xs text-teal-800"><FileText size={12} /><span className="truncate">{doc.title}</span><button type="button" aria-label={`移除${doc.title}`} onClick={() => setLinkedDocs((current) => current.filter((d) => d.id !== doc.id))}><X size={12} /></button></span>)}</div><div className="flex items-end gap-2"><textarea ref={inputRef} value={text} onChange={(e) => setText(e.target.value)} onKeyDown={onKeyDown} rows={2} placeholder="描述你的问题…（Enter 发送，Shift + Enter 换行）" className="max-h-32 min-h-[58px] flex-1 resize-y rounded-xl border border-slate-200 px-3.5 py-3 text-sm leading-5 outline-none transition focus:border-teal-500 focus:ring-2 focus:ring-teal-500/10" /><Button variant="brand" type="submit" disabled={!text.trim() || sending} className="h-[42px]"><Send size={15} />发送</Button></div><div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-slate-500"><div className="relative"><button type="button" onClick={() => setPickerOpen((open) => !open)} className="inline-flex items-center gap-1.5 rounded-lg px-2 py-1.5 hover:bg-slate-100"><BookOpen size={13} />引用资料<ChevronDown size={12} /></button>{pickerOpen && <div className="absolute bottom-full left-0 z-20 mb-2 w-72 rounded-2xl border border-slate-200 bg-white p-2 shadow-xl"><div className="relative"><Search className="absolute left-2.5 top-1/2 -translate-y-1/2 text-slate-400" size={13} /><input value={docQuery} onChange={(e) => setDocQuery(e.target.value)} placeholder="搜索你的资料" className="h-8 w-full rounded-lg bg-slate-50 pl-8 pr-2 text-xs outline-none" /></div><div className="mt-1 max-h-48 overflow-y-auto">{filteredDocs.map((doc) => { const checked = linkedDocs.some((item) => item.id === doc.id); return <button key={doc.id} type="button" onClick={() => setLinkedDocs((current) => checked ? current.filter((item) => item.id !== doc.id) : [...current, doc])} className="flex w-full items-center gap-2 rounded-lg px-2 py-2 text-left text-xs hover:bg-slate-50"><FileText size={13} className="text-slate-400" /><span className="flex-1 truncate">{doc.title}</span>{checked && <Check size={13} className="text-teal-700" />}</button>; })}{!filteredDocs.length && <p className="px-2 py-4 text-center text-xs text-slate-400">没有找到资料</p>}</div><Link href="/library" className="block border-t border-slate-100 px-2 pt-2 text-xs text-teal-700">前往资料库</Link></div>}</div><label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={autoRetrieve} onChange={(e) => setAutoRetrieve(e.target.checked)} className="accent-teal-700" />自动检索</label><div className="flex rounded-lg bg-slate-100 p-0.5"><button type="button" onClick={() => setDepth("fast")} className={`rounded-md px-2.5 py-1 ${depth === "fast" ? "bg-white text-teal-800 shadow-sm" : ""}`}>极速</button><button type="button" onClick={() => setDepth("strong")} className={`rounded-md px-2.5 py-1 ${depth === "strong" ? "bg-white text-teal-800 shadow-sm" : ""}`}>深度</button></div>{models && models.profiles.length > 0 && <div className="flex items-center gap-1"><span>模型</span><AppSelect value={profileId || models.active_profile_id} options={[{ value: "default", label: "系统默认" }, ...models.profiles.map((profile) => ({ value: profile.id, label: profile.name }))]} onChange={setProfileId} ariaLabel="自定义模型" size="sm" className="w-36" /></div>}<Link href="/settings?tab=models" className="ml-auto text-teal-700 hover:underline">配置模型</Link></div></form>
    </section>
    <Modal open={Boolean(citation)} title={citationPreview?.title ?? citation?.doc_title ?? citation?.title ?? "引用资料"} subtitle={citation?.heading_path ?? "对话引用"} onClose={() => { setCitation(null); setCitationPreview(null); }} maxWidthClass="max-w-3xl" footer={<>{citation && <Link href={`/library?doc=${encodeURIComponent(citation.doc_id)}`} className="inline-flex h-9 items-center rounded-lg bg-[#0F3D3E] px-4 text-sm font-medium text-white">前往资料库</Link>}<Button variant="secondary" onClick={() => setCitation(null)}>关闭</Button></>}>{citationPreview ? <MarkdownContent content={citationPreview.content} /> : citation ? <div className="rounded-xl bg-teal-50 p-4 text-sm leading-6 text-slate-700">{citation.snippet ?? citation.content ?? "正在读取引用内容…"}</div> : null}</Modal>
  </div>;
}
