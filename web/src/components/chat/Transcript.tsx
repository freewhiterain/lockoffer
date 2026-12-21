"use client";

import { memo, useLayoutEffect, useRef, useState } from "react";
import Link from "next/link";
import { ArrowDown, ArrowUpRight, Check, ChevronUp, Copy, Paperclip, Send } from "lucide-react";
import { Loading, Notice } from "@/components/kit";
import MarkdownContent from "@/components/ui/MarkdownContent";
import { loadAuthSession } from "@/lib/auth";
import { type Citation, type Message, type useChat } from "./useChat";
import s from "./chat.module.css";

function Reference({ citation: c }: { citation: Citation }) {
  const query = new URLSearchParams();
  if (c.document_id) query.set("document_id", c.document_id);
  if (c.chunk_id) query.set("chunk_id", c.chunk_id);
  const external = c.url && /^https?:\/\//i.test(c.url) ? c.url : null;
  return (
    <details className={s.source}>
      <summary>
        {c.index != null && `[${c.index}] `}
        {c.title || "参考资料"} {c.heading_path}
        {c.source_available === false && "（原文已不可用）"}
      </summary>
      {c.quote && <blockquote>{c.quote}</blockquote>}
      {c.source_available === false ? null : c.document_id ? (
        <Link className={s.link} href={"/library?" + query}>
          定位原文
          <ArrowUpRight size={15} />
        </Link>
      ) : external ? (
        <a className={s.link} href={external} target="_blank" rel="noopener noreferrer">
          打开来源
          <ArrowUpRight size={15} />
        </a>
      ) : c.topic_key ? (
        <Link className={s.link} href={"/question-bank?focus=" + encodeURIComponent(c.topic_key)}>
          查看考点
        </Link>
      ) : null}
    </details>
  );
}
const Reply = memo(function Reply({ message }: { message: Message }) {
  const [copy, setCopy] = useState("");
  // Numbers belong to the answer, not to the document or its position in this list.
  const sources = new Map(
    message.citations_json?.map((item, i) => [item.index ?? `legacy-${i}`, item]),
  );
  function copyAnswer() {
    void (async () => {
      try {
        await navigator.clipboard.writeText(message.content);
        setCopy("已复制");
      } catch {
        setCopy("请选中文字手动复制");
      }
    })();
  }
  return (
    <article className={s.answer}>
      <div className={s.signature}>
        <Send size={15} />
        求职助手
        {message.content && (
          <button className={s.link} onClick={copyAnswer} aria-label="复制回答">
            {copy === "已复制" ? <Check size={14} /> : <Copy size={14} />}
            <span role="status">{copy}</span>
          </button>
        )}
      </div>
      {message.content ? (
        <MarkdownContent content={message.content} />
      ) : (
        <span className="muted" role="status">
          正在准备回答…
        </span>
      )}
      {message.interrupted && <small className={s.warning}>回答未完成</small>}
      {sources.size > 0 && (
        <div className={s.references}>
          <h3>引用来源</h3>
          {Array.from(sources, ([key, item]) => (
            <Reference key={key} citation={item} />
          ))}
        </div>
      )}
    </article>
  );
});

const starters = [
  "结合我的经历，找出最值得准备的三个面试考点。",
  "帮我把一个项目讲清楚。先问我项目背景，再追问个人贡献和结果。",
  "怎样向面试官解释一次技术取舍？",
];
export default function Transcript({
  chat,
  onChoose,
}: {
  chat: ReturnType<typeof useChat>;
  onChoose: (text: string) => void;
}) {
  const { messages, loading, busy, historyError, cursor, current } = chat;
  const scroll = useRef<HTMLDivElement>(null);
  const pin = useRef(true);
  const anchor = useRef<number | null>(null);
  const [away, setAway] = useState(false);
  const name = loadAuthSession()?.user.name || "我";
  function bottom() {
    if (scroll.current) scroll.current.scrollTop = scroll.current.scrollHeight;
    pin.current = true;
    setAway(false);
  }
  useLayoutEffect(() => {
    pin.current = true;
    anchor.current = null;
    setAway(false);
  }, [current?.id, loading]);
  useLayoutEffect(() => {
    const el = scroll.current;
    if (!el) return;
    if (anchor.current != null) {
      el.scrollTop = el.scrollHeight - anchor.current;
      anchor.current = null;
    } else if (pin.current || messages.at(-1)?.content === "") bottom();
  }, [messages]);
  return (
    <div className={s.transcript}>
      <div
        className={s.scroll}
        tabIndex={0}
        role="region"
        aria-label="对话内容"
        ref={scroll}
        onScroll={(e) => {
          const el = e.currentTarget;
          pin.current = el.scrollHeight - el.scrollTop - el.clientHeight < 90;
          setAway(!pin.current);
        }}
      >
        <div className={s.flow}>
          {loading ? (
            <Loading />
          ) : historyError ? (
            <Notice retry={() => chat.open(current)}>{historyError}</Notice>
          ) : messages.length === 0 ? (
            <section className={s.empty}>
              <Send size={35} strokeWidth={1.45} />
              <h2>今天想准备什么？</h2>
              <p>可以先选一个问题，再补充你的项目或目标岗位。</p>
              {(chat.suggestions.length ? chat.suggestions : starters).map((text) => (
                <button key={text} onClick={() => onChoose(text)} disabled={!!busy}>
                  {text}
                  <ArrowUpRight size={17} />
                </button>
              ))}
            </section>
          ) : (
            <>
              {cursor && (
                <button
                  className={s.older}
                  disabled={!!busy}
                  onClick={async () => {
                    const el = scroll.current;
                    if (el) anchor.current = el.scrollHeight - el.scrollTop;
                    if (!(await chat.older())) anchor.current = null;
                  }}
                >
                  <ChevronUp size={14} />
                  {busy === "older" ? "正在加载…" : "加载更早的消息"}
                </button>
              )}
              {messages.map((row) =>
                row.role === "user" ? (
                  <div className={"ml-auto " + s.mine} key={row.id}>
                    <strong>{name}</strong>
                    <p>{row.content}</p>
                    {!!row.referenced_doc_ids?.length && (
                      <small>
                        <Paperclip size={13} />
                        已选 {new Set(row.referenced_doc_ids).size} 份资料
                      </small>
                    )}
                  </div>
                ) : (
                  <Reply key={row.id} message={row} />
                ),
              )}
            </>
          )}
        </div>
      </div>
      {away && (
        <button className={"button secondary " + s.bottom} onClick={bottom}>
          <ArrowDown size={14} />
          回到底部
        </button>
      )}
    </div>
  );
}
