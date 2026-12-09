"use client";

import {
  ArrowUp,
  BookOpen,
  Check,
  ChevronDown,
  ChevronRight,
  CircleStop,
  FileText,
  LoaderCircle,
  MessageCircle,
  Plus,
  Search,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession } from "@/lib/auth";
import { streamApiEvents } from "@/lib/sse";

interface ChatThread {
  id: string;
  title: string;
  context_application_id: string | null;
  updated_at?: string;
}

interface LibraryDocument {
  id: string;
  title: string;
  parse_status: string;
  chunk_count: number;
}

interface Citation {
  index: number;
  document_id: string;
  chunk_id?: string;
  title: string;
  heading_path: string;
  quote: string;
}

interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations: Citation[];
}

interface ApplicationOption {
  id: string;
  company: string;
  title: string;
}

function asCitation(value: unknown): Citation | null {
  if (!value || typeof value !== "object") return null;
  const source = value as Partial<Citation>;
  if (
    typeof source.title !== "string" ||
    typeof source.document_id !== "string" ||
    typeof source.quote !== "string"
  ) return null;
  return {
    index: typeof source.index === "number" ? source.index : 1,
    document_id: source.document_id,
    chunk_id: source.chunk_id,
    title: source.title,
    heading_path: source.heading_path ?? "",
    quote: source.quote,
  };
}

function fromHistory(value: Record<string, unknown>): ChatMessage | null {
  if (value.role !== "user" && value.role !== "assistant") return null;
  const citations = Array.isArray(value.citations_json)
    ? value.citations_json.map(asCitation).filter((item): item is Citation => item !== null)
    : [];
  return {
    id: String(value.id ?? crypto.randomUUID()),
    role: value.role,
    content: typeof value.content === "string" ? value.content : "",
    citations,
  };
}

function renderInlineMarkdown(text: string): React.ReactNode[] {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return <strong key={idx}>{part.slice(2, -2)}</strong>;
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return <code key={idx}>{part.slice(1, -1)}</code>;
    }
    return <React.Fragment key={idx}>{part}</React.Fragment>;
  });
}

function ChatMarkdown({ content }: { content: string }) {
  const lines = content.replace(/\r\n/g, "\n").split("\n");
  const blocks: React.ReactNode[] = [];
  let listItems: string[] = [];
  let listOrdered = false;

  const flushList = (keyPrefix: number) => {
    if (!listItems.length) return;
    const Tag = listOrdered ? "ol" : "ul";
    blocks.push(
      <Tag key={`list-${keyPrefix}`}>
        {listItems.map((item, idx) => (
          <li key={idx}>{renderInlineMarkdown(item)}</li>
        ))}
      </Tag>,
    );
    listItems = [];
  };

  lines.forEach((rawLine, index) => {
    const line = rawLine.trim();
    if (!line) {
      flushList(index);
      return;
    }
    const ulMatch = line.match(/^[-*•]\s+(.*)$/);
    if (ulMatch) {
      if (listItems.length && listOrdered) flushList(index);
      listOrdered = false;
      listItems.push(ulMatch[1]);
      return;
    }
    const olMatch = line.match(/^\d+[.)]\s+(.*)$/);
    if (olMatch) {
      if (listItems.length && !listOrdered) flushList(index);
      listOrdered = true;
      listItems.push(olMatch[1]);
      return;
    }
    flushList(index);
    const headingMatch = line.match(/^#{1,4}\s+(.*)$/);
    if (headingMatch) {
      blocks.push(<h4 key={`h-${index}`}>{renderInlineMarkdown(headingMatch[1])}</h4>);
      return;
    }
    blocks.push(<p key={`p-${index}`}>{renderInlineMarkdown(line)}</p>);
  });
  flushList(lines.length);

  return <div className="chat-markdown">{blocks}</div>;
}

export default function ChatPage() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const sourceParam = searchParams.get("doc_id");
  const applicationParam = searchParams.get("application_id");
  const [token, setToken] = useState<string | null>(null);
  const [threads, setThreads] = useState<ChatThread[]>([]);
  const [activeThread, setActiveThread] = useState<ChatThread | null>(null);
  const [documents, setDocuments] = useState<LibraryDocument[]>([]);
  const [applications, setApplications] = useState<ApplicationOption[]>([]);
  const [selectedApplication, setSelectedApplication] = useState(applicationParam ?? "");
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [suggestions, setSuggestions] = useState<string[]>([]);
  const [selectedDocumentIds, setSelectedDocumentIds] = useState<string[]>([]);
  const [referencePickerOpen, setReferencePickerOpen] = useState(false);
  const [autoRetrieve, setAutoRetrieve] = useState(false);
  const [model, setModel] = useState<"fast" | "strong">("fast");
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(true);
  const [streaming, setStreaming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const indexedDocuments = useMemo(
    () => documents.filter((item) => item.parse_status === "indexed" || item.parse_status === "completed"),
    [documents],
  );

  const loadMessages = useCallback(async (accessToken: string, threadId: string) => {
    const result = await apiRequest<{ items: Array<Record<string, unknown>> }>(
      `/chat/threads/${threadId}/messages`,
      { accessToken },
    );
    setMessages(result.items.map(fromHistory).filter((item): item is ChatMessage => item !== null));
  }, []);

  const createThread = useCallback(async (accessToken: string, applicationId?: string) => {
    const payload = applicationId ? { context_application_id: applicationId } : {};
    const result = await apiRequest<{ thread: ChatThread; suggestions: string[] }>("/chat/threads", {
      method: "POST",
      accessToken,
      body: JSON.stringify(payload),
    });
    setActiveThread(result.thread);
    setThreads((current) => [result.thread, ...current.filter((thread) => thread.id !== result.thread.id)]);
    setSuggestions(result.suggestions);
    setMessages([]);
    return result.thread;
  }, []);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      setLoading(false);
      return;
    }
    const accessToken = session.access_token;
    setToken(accessToken);
    let cancelled = false;
    async function initialize() {
      try {
        const [threadResult, documentResult, boardResult] = await Promise.all([
          apiRequest<ChatThread[]>("/chat/threads", { accessToken }),
          apiRequest<{ items: LibraryDocument[] }>("/library/documents?page=1&page_size=100", {
            accessToken,
          }),
          apiRequest<{ columns?: Array<{ items?: Array<{ id: string; company: string; title: string }> }> }>(
            "/applications/board",
            { accessToken },
          ).catch(() => ({ columns: [] })),
        ]);
        if (cancelled) return;
        const loadedThreads = threadResult;
        const loadedDocuments = documentResult.items;
        const loadedApplications = (boardResult.columns ?? []).flatMap((column) => column.items ?? []);
        setThreads(loadedThreads);
        setDocuments(loadedDocuments);
        setApplications(loadedApplications);
        if (sourceParam && loadedDocuments.some((document) => document.id === sourceParam)) {
          setSelectedDocumentIds([sourceParam]);
          setReferencePickerOpen(true);
        }
        if (applicationParam && loadedApplications.some((application) => application.id === applicationParam)) {
          setSelectedApplication(applicationParam);
        }
        const existing = loadedThreads[0];
        if (existing) {
          setActiveThread(existing);
          await loadMessages(accessToken, existing.id);
          setSuggestions([]);
        } else {
          await createThread(accessToken, applicationParam ?? undefined);
        }
      } catch (cause) {
        if (!cancelled) {
          setError(cause instanceof ApiError ? cause.message : "AI 搭档暂时无法连接，请稍后重试");
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    void initialize();
    return () => {
      cancelled = true;
      abortRef.current?.abort();
    };
  }, [applicationParam, createThread, loadMessages, router, sourceParam]);

  async function openThread(thread: ChatThread) {
    if (!token || streaming || activeThread?.id === thread.id) return;
    setActiveThread(thread);
    setSuggestions([]);
    setError(null);
    try {
      await loadMessages(token, thread.id);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "对话记录读取失败");
    }
  }

  async function sendMessage(contentOverride?: string) {
    const content = (contentOverride ?? input).trim();
    if (!token || !activeThread || !content || streaming) return;
    const thread = activeThread;
    const accessToken = token;
    const userMessage: ChatMessage = {
      id: `user-${Date.now()}`,
      role: "user",
      content,
      citations: [],
    };
    const assistantId = `assistant-${Date.now()}`;
    setMessages((current) => [
      ...current,
      userMessage,
      { id: assistantId, role: "assistant", content: "", citations: [] },
    ]);
    setInput("");
    setSuggestions([]);
    setStreaming(true);
    setError(null);
    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamApiEvents(`/chat/threads/${thread.id}/messages`, {
        accessToken,
        signal: controller.signal,
        body: {
          content,
          model,
          referenced_doc_ids: selectedDocumentIds,
          auto_retrieve: autoRetrieve,
        },
        onEvent: ({ event, data }) => {
          const payload = data && typeof data === "object" ? data as Record<string, unknown> : {};
          if (event === "delta" && typeof payload.content === "string") {
            setMessages((current) => current.map((message) => message.id === assistantId
              ? { ...message, content: message.content + payload.content }
              : message));
          } else if (event === "citation") {
            const citation = asCitation(payload);
            if (citation) {
              setMessages((current) => current.map((message) => message.id === assistantId
                ? { ...message, citations: [...message.citations, citation] }
                : message));
            }
          } else if (event === "error") {
            setError(typeof payload.message === "string" ? payload.message : "AI 搭档暂时无法回答");
          }
        },
      });
      setThreads((current) => current.map((item) => item.id === thread.id
        ? { ...item, title: item.title === "新对话" ? content.slice(0, 72) : item.title }
        : item));
    } catch (cause) {
      if (!(cause instanceof Error && cause.name === "AbortError")) {
        setError(cause instanceof ApiError ? cause.message : "消息发送失败，请重试");
      }
    } finally {
      abortRef.current = null;
      setStreaming(false);
    }
  }

  function onSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    void sendMessage();
  }

  function onInputKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      void sendMessage();
    }
  }

  function toggleDocument(documentId: string) {
    setSelectedDocumentIds((current) => current.includes(documentId)
      ? current.filter((id) => id !== documentId)
      : [...current, documentId]);
  }

  return (
    <div className="chat-page">
      <aside aria-label="最近对话" className="chat-thread-sidebar">
        <div className="chat-thread-heading"><div><p className="workspace-eyebrow">YOUR AI PARTNER</p><h1>AI 搭档</h1></div>
          <button aria-label="新建对话" className="chat-new-thread" onClick={() => token && void createThread(token, selectedApplication || undefined)} type="button"><Plus size={16} /></button>
        </div>
        <label className="chat-thread-search"><Search size={14} /><input aria-label="搜索对话" placeholder="搜索最近对话" /></label>
        <div className="chat-thread-list">
          {threads.map((thread) => (
            <button aria-current={activeThread?.id === thread.id ? "page" : undefined} className={activeThread?.id === thread.id ? "chat-thread is-active" : "chat-thread"} key={thread.id} onClick={() => void openThread(thread)} type="button">
              <MessageCircle size={14} /><span>{thread.title}</span><ChevronRight size={13} />
            </button>
          ))}
        </div>
        <div className="chat-sidebar-foot"><Sparkles size={14} /><span>对话会结合你的长期记忆</span></div>
      </aside>

      <section className="chat-main">
        <header className="chat-main-header">
          <div><p className="workspace-eyebrow">MEMORY-AWARE COACHING</p><h2>{activeThread?.title ?? "正在准备对话"}</h2></div>
          <label className="chat-application-select"><span>关联投递</span><select aria-label="关联投递" onChange={(event) => setSelectedApplication(event.target.value)} value={selectedApplication}>
            <option value="">不关联</option>
            {applications.map((application) => <option key={application.id} value={application.id}>{application.company} · {application.title}</option>)}
          </select></label>
        </header>

        {error && <p className="career-error" role="alert">{error}</p>}
        {loading ? (
          <div className="career-loading" role="status"><LoaderCircle className="career-spinner" size={16} />正在准备你的对话…</div>
        ) : (
          <div aria-label="对话内容" className="chat-conversation">
            {!messages.length ? (
              <section className="chat-welcome">
                <div className="chat-welcome-mark"><Sparkles size={20} /></div>
                <p className="workspace-eyebrow">A CLEAR NEXT STEP</p>
                <h3>今天先把最重要的一件事想清楚。</h3>
                <p>我会结合你的求职目标、练习记录和引用资料，给你有出处的建议。</p>
                {suggestions.length > 0 && <div aria-label="优先建议" className="chat-suggestions">
                  {suggestions.map((suggestion) => <button key={suggestion} onClick={() => void sendMessage(suggestion)} type="button"><span>{suggestion}</span><ArrowUp size={14} /></button>)}
                </div>}
                {!messages.length && <label className="chat-context-hint">新对话可绑定投递，加入公司 JD 与面试时间上下文。</label>}
              </section>
            ) : (
              <div className="chat-message-list">
                {messages.map((message) => (
                  <article className={`chat-message is-${message.role}`} key={message.id}>
                    <div className="chat-message-avatar">{message.role === "assistant" ? <Sparkles size={14} /> : "我"}</div>
                    <div className="chat-message-body">
                      <p className="chat-message-label">{message.role === "assistant" ? "LockOffer AI 搭档" : "你"}</p>
                      <div className="chat-message-content">{message.content ? <ChatMarkdown content={message.content} /> : (streaming && message.role === "assistant" ? <span className="chat-thinking"><LoaderCircle className="career-spinner" size={13} />正在梳理上下文…</span> : null)}</div>
                      {message.citations.length > 0 && <div aria-label="回答来源" className="chat-citations">
                        {message.citations.map((citation) => <button key={`${message.id}-${citation.chunk_id ?? citation.index}`} onClick={() => setActiveCitation(citation)} type="button"><BookOpen size={13} /><span>{citation.title}<small>{citation.heading_path || "原文片段"}</small></span><ChevronRight size={13} /></button>)}
                      </div>}
                    </div>
                  </article>
                ))}
              </div>
            )}
          </div>
        )}

        <form className="chat-composer" onSubmit={onSubmit}>
          {selectedDocumentIds.length > 0 && <div aria-label="已引用资料" className="chat-selected-sources">
            {selectedDocumentIds.map((id) => {
              const document = indexedDocuments.find((item) => item.id === id);
              return document ? <button key={id} onClick={() => toggleDocument(id)} type="button"><FileText size={12} />{document.title}<X size={12} /></button> : null;
            })}
          </div>}
          {referencePickerOpen && <div aria-label="选择引用资料" className="chat-reference-picker">
            <div className="chat-reference-heading"><span>选择资料来源</span><button aria-label="关闭资料选择" onClick={() => setReferencePickerOpen(false)} type="button"><X size={14} /></button></div>
            {indexedDocuments.length ? indexedDocuments.map((document) => <label key={document.id}>
              <input checked={selectedDocumentIds.includes(document.id)} onChange={() => toggleDocument(document.id)} type="checkbox" />
              <span>{document.title}<small>{document.chunk_count} 个片段</small></span>
              {selectedDocumentIds.includes(document.id) && <Check size={14} />}
            </label>) : <p>还没有已索引的资料，先去资料库上传一份吧。</p>}
          </div>}
          <textarea aria-label="发送给 AI 搭档" onChange={(event) => setInput(event.target.value)} onKeyDown={onInputKeyDown} placeholder="说说你正在准备的问题…（Enter 发送，Shift + Enter 换行）" rows={2} value={input} />
          <div className="chat-composer-footer">
            <div className="chat-composer-controls">
              <button aria-expanded={referencePickerOpen} className="chat-reference-toggle" onClick={() => setReferencePickerOpen((current) => !current)} type="button"><BookOpen size={14} />引用资料{selectedDocumentIds.length > 0 && <span>{selectedDocumentIds.length}</span>}<ChevronDown size={12} /></button>
              <label className="chat-auto-retrieve"><input checked={autoRetrieve} onChange={(event) => setAutoRetrieve(event.target.checked)} type="checkbox" />自动检索</label>
              <div aria-label="选择模型" className="chat-model-switch"><button aria-pressed={model === "fast"} onClick={() => setModel("fast")} type="button">极速</button><button aria-pressed={model === "strong"} onClick={() => setModel("strong")} type="button">深度</button></div>
            </div>
            {streaming ? <button aria-label="停止生成" className="chat-send-button is-stop" onClick={() => abortRef.current?.abort()} type="button"><CircleStop size={16} />停止</button> : <button aria-label="发送消息" className="chat-send-button" disabled={!input.trim() || loading} type="submit"><Send size={15} /></button>}
          </div>
        </form>
      </section>

      {activeCitation && <div className="career-modal-backdrop" onMouseDown={() => setActiveCitation(null)}>
        <section aria-label="引用原文" aria-modal="true" className="chat-citation-dialog" onMouseDown={(event) => event.stopPropagation()} role="dialog">
          <header><div><p className="workspace-eyebrow">SOURCE {activeCitation.index} · VERIFIED EXCERPT</p><h2>{activeCitation.title}</h2><span>{activeCitation.heading_path}</span></div><button aria-label="关闭引用原文" onClick={() => setActiveCitation(null)} type="button"><X size={16} /></button></header>
          <blockquote>{activeCitation.quote}</blockquote>
          <footer><button className="button button-secondary" onClick={() => { setActiveCitation(null); router.push(`/library`); }} type="button">前往资料库</button><button className="button button-primary" onClick={() => setActiveCitation(null)} type="button">关闭</button></footer>
        </section>
      </div>}
    </div>
  );
}
