"use client";

import { useRef, useState } from "react";
import {
  ArrowUp,
  BookOpen,
  BriefcaseBusiness,
  History,
  MessageSquare,
  Paperclip,
  Plus,
  RefreshCw,
  Search,
  SlidersHorizontal,
  Square,
  X,
} from "lucide-react";
import { Dialog, Notice } from "@/components/kit";
import SourcePicker, { type Source } from "@/components/chat/SourcePicker";
import Transcript from "@/components/chat/Transcript";
import { useChat, useResource } from "@/components/chat/useChat";
import type { ApplicationBoard, ChatThread, ModelSettingsResponse } from "@/lib/types";
import { formatShortDate } from "@/lib/format";
import s from "@/components/chat/chat.module.css";

type Draft = { text: string; sources: Source[] };
const blank: Draft = { text: "", sources: [] };
const commands = [
  "/找题 ",
  "/联网找题 ",
  "/抽题 ",
  "/有用 ",
  "/不相关 ",
  "/有误 ",
  "/撤销反馈 ",
  "/贡献 ",
  "/撤回贡献 ",
];
const descriptions = [
  "输入岗位名，优先查找本地题目",
  "输入公开岗位名，允许联网补充题目",
  "抽一道标记为有用的练习题",
  "标记联网题有用",
  "标记题目与岗位无关",
  "标记题目有误",
  "撤销评价和贡献",
  "将题目、来源域名和评价提交审核",
  "保留个人评价，撤回贡献",
];

function Threads({
  threads,
  current,
  select,
  busy,
}: {
  threads: ChatThread[];
  current?: string;
  select: (thread: ChatThread) => void;
  busy: boolean;
}) {
  const [query, setQuery] = useState("");
  const filtered = threads.filter((t) =>
    t.title.toLowerCase().includes(query.trim().toLowerCase()),
  );
  return (
    <div className={s.threads}>
      <label className={s.filter}>
        <Search size={16} />
        <input
          type="search"
          aria-label="搜索对话"
          value={query}
          placeholder="搜索最近对话"
          onChange={(e) => setQuery(e.target.value)}
        />
      </label>
      <div className={s.threadList}>
        {!filtered.length && (
          <p className="muted">{query ? "未找到匹配的对话。" : "还没有对话记录。"}</p>
        )}
        {filtered.map((thread) => (
          <button
            key={thread.id}
            disabled={busy}
            aria-current={thread.id === current ? "page" : undefined}
            onClick={() => select(thread)}
          >
            {thread.context_application_id ? (
              <BriefcaseBusiness size={16} aria-label="已关联投递" />
            ) : (
              <MessageSquare size={16} />
            )}
            <span>
              <strong>{thread.title}</strong>
              <small>{formatShortDate(thread.updated_at)}</small>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

export default function ChatPage() {
  const chat = useChat();
  const board = useResource<ApplicationBoard>("/applications/board");
  const settings = useResource<ModelSettingsResponse>("/settings/models");
  const applications = board.data?.columns.flatMap((c) => c.items) ?? [];
  const profiles = settings.data ? [settings.data.default_profile, ...settings.data.profiles] : [];
  const [profile, setProfile] = useState("");
  const activeProfile =
    profiles.find((p) => p.id === (profile || settings.data?.active_profile_id)) ?? profiles[0];
  const [model, setModel] = useState<"fast" | "strong">("fast");
  const [retrieve, setRetrieve] = useState(false);
  const [dialog, setDialog] = useState<"new" | "history" | "sources" | "commands" | null>(null);
  const [title, setTitle] = useState("");
  const [application, setApplication] = useState("");
  const [draft, setDraft] = useState<Draft>(blank);
  const cached = useRef(new Map<string, Draft>());
  const field = useRef<HTMLTextAreaElement>(null);
  const active = chat.current;
  const context = applications.find((item) => item.id === active?.context_application_id);
  const pending = !!chat.busy;
  const sending = chat.busy === "sending";
  const locked = pending || chat.loading || !!chat.historyError;
  const text = draft.text.trim();
  const command = commands.some((c) => text.startsWith(c.trim()));
  const conflict = command && draft.sources.length > 0;
  const canSend = !locked && !!text && !conflict && draft.text.length <= 12000;
  function choose(value: string) {
    setDraft({ ...draft, text: value });
    setDialog(null);
    window.requestAnimationFrame(() => field.current?.focus());
  }
  function switchTo(thread: ChatThread) {
    setDialog(null);
    if (thread.id === active?.id) return;
    if (active) cached.current.set(active.id, draft);
    setDraft(cached.current.get(thread.id) ?? blank);
    void chat.open(thread);
  }
  function openNew() {
    chat.clearError();
    setTitle("");
    setApplication("");
    setDialog("new");
  }
  async function create() {
    if (await chat.start(title, application)) {
      if (active) {
        cached.current.set(active.id, draft);
        setDraft(blank);
      }
      setDialog(null);
      window.requestAnimationFrame(() => field.current?.focus());
    }
  }
  async function submit() {
    if (!canSend) return;
    const success = await chat.send({
      content: text,
      model,
      profile_id: activeProfile?.id,
      referenced_doc_ids: draft.sources.map((doc) => doc.id),
      auto_retrieve: !command && retrieve && !draft.sources.length,
    });
    if (success) {
      setDraft(blank);
      if (active) cached.current.delete(active.id);
    }
    window.requestAnimationFrame(() => field.current?.focus());
  }
  const list = (
    <Threads threads={chat.threads} current={active?.id} select={switchTo} busy={pending} />
  );
  return (
    <div className={"page " + s.chat}>
      <aside className={s.sidebar} aria-label="最近对话">
        <button className="button" onClick={openNew} disabled={pending || chat.loading}>
          <Plus size={17} />
          新对话
        </button>
        {list}
      </aside>
      <section className={s.room}>
        <header className={s.header}>
          <button
            className={"icon-button " + s.mobile}
            onClick={() => setDialog("history")}
            aria-label="对话记录"
          >
            <History size={19} />
          </button>
          <div>
            <h1>{active?.title || "求职助手"}</h1>
            {active?.context_application_id && (
              <p className="muted">
                <BriefcaseBusiness size={14} />
                {context ? context.company + " · " + context.title : "已关联投递"}
              </p>
            )}
          </div>
          {active && (
            <button
              className="icon-button"
              aria-label="同步对话记录"
              title="同步对话记录"
              disabled={pending || chat.loading}
              onClick={() => chat.open(active)}
            >
              <RefreshCw size={16} />
            </button>
          )}
          <button
            className={"icon-button " + s.mobile}
            onClick={openNew}
            disabled={pending || chat.loading}
            aria-label="新建对话"
          >
            <Plus size={19} />
          </button>
        </header>
        <Transcript
          chat={chat}
          onChoose={(value) => choose(draft.text ? [draft.text, value].join("\n") : value)}
        />
        <div className={s.footer}>
          {chat.error && dialog !== "new" && (
            <Notice>
              {chat.error} {active && <button onClick={() => chat.open(active)}>同步记录</button>}{" "}
              <button onClick={chat.clearError} aria-label="关闭提示">
                <X size={14} />
              </button>
            </Notice>
          )}
          {settings.error && (
            <Notice retry={settings.retry}>模型列表无法加载，将使用账户当前配置。</Notice>
          )}
          <form
            className={s.compose}
            onSubmit={(e) => {
              e.preventDefault();
              void submit();
            }}
          >
            {!!draft.sources.length && (
              <div className={s.attached}>
                {draft.sources.map((source) => (
                  <button
                    key={source.id}
                    type="button"
                    disabled={locked}
                    aria-label={"移除 " + source.title}
                    onClick={() =>
                      setDraft({
                        ...draft,
                        sources: draft.sources.filter((d) => d.id !== source.id),
                      })
                    }
                  >
                    <Paperclip size={13} />
                    <span>{source.title}</span>
                    <X size={13} />
                  </button>
                ))}
              </div>
            )}
            {draft.text.length > 12000 ? (
              <p className={s.warning}>单条问题最多 12000 字，请精简后再发送。</p>
            ) : conflict ? (
              <p className={s.warning}>找题和反馈需要单独发送，请先移除引用资料。</p>
            ) : text.startsWith("/联网找题") ? (
              <p className={s.warning}>岗位名可能会发送给搜索服务，请勿填写个人信息。</p>
            ) : null}
            <textarea
              ref={field}
              aria-label="描述你的问题"
              rows={3}
              maxLength={12000}
              disabled={locked}
              placeholder={sending ? "正在生成回答…" : "描述你的问题，或引用资料一起讨论"}
              value={sending ? "" : draft.text}
              onChange={(e) => setDraft({ ...draft, text: e.target.value })}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing &&
                  e.keyCode !== 229
                ) {
                  e.preventDefault();
                  void submit();
                }
              }}
            />
            <div className={s.tools}>
              <button
                type="button"
                className={s.tool}
                aria-label="引用资料"
                disabled={locked || command}
                onClick={() => setDialog("sources")}
              >
                <Paperclip size={16} />
                <span>引用资料</span>
              </button>
              <button
                type="button"
                className={s.tool}
                aria-label="找题指令"
                disabled={locked}
                onClick={() => setDialog("commands")}
              >
                <BookOpen size={16} />
                <span>找题指令</span>
              </button>
              <label
                title={
                  draft.sources.length
                    ? "已指定资料，只会在所选文档中检索"
                    : "根据问题搜索个人和公共资料"
                }
              >
                <input
                  type="checkbox"
                  disabled={locked || !!draft.sources.length || command}
                  checked={retrieve && !draft.sources.length && !command}
                  onChange={(e) => setRetrieve(e.target.checked)}
                />
                自动检索
              </label>
              {sending ? (
                <button type="button" className="button secondary" onClick={chat.stop}>
                  <Square size={14} />
                  停止生成
                </button>
              ) : (
                <button className="button" disabled={!canSend} aria-label="发送">
                  <ArrowUp size={17} />
                  <span>发送</span>
                </button>
              )}
            </div>
          </form>
          <div className={s.options}>
            <SlidersHorizontal size={15} aria-hidden />
            <select
              disabled={pending || !profiles.length}
              aria-label="模型配置"
              value={activeProfile?.id ?? ""}
              onChange={(e) => setProfile(e.target.value)}
            >
              {!profiles.length && <option value="">当前配置</option>}
              {profiles.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.name}
                </option>
              ))}
            </select>
            <select
              disabled={pending}
              aria-label="模型选择"
              value={model}
              onChange={(e) => setModel(e.target.value === "fast" ? "fast" : "strong")}
            >
              <option value="fast">
                快速{activeProfile ? " · " + activeProfile.model_fast : ""}
              </option>
              <option value="strong">
                深度
                {activeProfile
                  ? " · " + (activeProfile.model_strong || activeProfile.model_fast)
                  : ""}
              </option>
            </select>
            <small>
              {draft.text.length > 10000 ? draft.text.length + " / 12000" : "Shift + Enter 换行"}
            </small>
          </div>
        </div>
      </section>
      {dialog === "history" && (
        <Dialog title="最近对话" onClose={() => setDialog(null)}>
          {list}
        </Dialog>
      )}
      {dialog === "new" && (
        <Dialog
          title="新对话"
          onClose={() => {
            if (!pending) {
              setDialog(null);
              chat.clearError();
            }
          }}
        >
          <form
            className="stack"
            onSubmit={(e) => {
              e.preventDefault();
              void create();
            }}
          >
            <label className="field">
              对话标题（可选）
              <input
                data-initial-focus
                value={title}
                maxLength={255}
                disabled={pending}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="留空时使用第一个问题"
              />
            </label>
            <label className="field">
              关联投递
              <select
                value={application}
                disabled={pending}
                onChange={(e) => setApplication(e.target.value)}
              >
                <option value="">不关联投递</option>
                {applications.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.company} · {item.title}
                  </option>
                ))}
              </select>
            </label>
            <p className="muted">
              关联后，助手会结合这份投递的岗位要求和面试安排回答。切换岗位时可以另开对话。
            </p>
            {board.error && <Notice retry={board.retry}>{board.error}</Notice>}
            {chat.error && <Notice>{chat.error}</Notice>}
            <button className="button" disabled={pending}>
              {pending ? "创建中…" : "创建对话"}
            </button>
          </form>
        </Dialog>
      )}
      {dialog === "sources" && (
        <SourcePicker
          selected={draft.sources}
          close={() => setDialog(null)}
          onApply={(sources) => {
            setDraft({ ...draft, sources });
            setDialog(null);
          }}
        />
      )}
      {dialog === "commands" && (
        <Dialog title="找题指令" onClose={() => setDialog(null)}>
          <div className="stack">
            <p className="muted">
              选择指令填入输入框，补充岗位名或题号后再发送。评价默认只对你可见。
            </p>
            <div className={s.commands}>
              {commands.map((cmd, i) => (
                <button key={cmd} onClick={() => choose(cmd + draft.text)}>
                  <strong>{cmd}</strong>
                  <span>{descriptions[i]}</span>
                </button>
              ))}
            </div>
          </div>
        </Dialog>
      )}
    </div>
  );
}
