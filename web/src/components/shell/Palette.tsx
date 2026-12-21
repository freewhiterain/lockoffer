import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { useRouter } from "next/navigation";
import {
  ArrowUpRight,
  BriefcaseBusiness,
  CalendarDays,
  FileText,
  LibraryBig,
  Network,
  type LucideIcon,
} from "lucide-react";
import { Dialog, Notice } from "@/components/kit";
import { apiRequest } from "@/lib/api";
import { shortcuts } from "./links";
import { canLeavePage } from "./useLeaveGuard";
import css from "./shell.module.css";

const kinds = {
  resume: ["简历", FileText],
  job: ["岗位", BriefcaseBusiness],
  document: ["资料", LibraryBig],
  topic: ["考点", Network],
  schedule: ["日程", CalendarDays],
} as const;

type Hit = { kind: keyof typeof kinds; title: string; subtitle: string; href: string };
type Destination = { title: string; href: string; icon: LucideIcon; subtitle?: string; label?: string };

function destinations(term: string, hits: Hit[]) {
  const query = term.toLowerCase();
  const items: Destination[] = shortcuts
    .filter(([name, href, , aliases]) =>
      [name, href, aliases].some((field) => field?.toLowerCase().includes(query)),
    )
    .map(([title, href, icon]) => ({ title, href, icon }));
  for (const hit of hits) {
    if (
      !hit ||
      !Object.hasOwn(kinds, hit.kind) ||
      typeof hit.title !== "string" ||
      typeof hit.subtitle !== "string" ||
      typeof hit.href !== "string" ||
      !/^\/[a-z]/.test(hit.href) ||
      items.some((item) => item.href === hit.href)
    ) continue;
    const [label, icon] = kinds[hit.kind];
    const duplicates = hits.filter(
      (other) => other?.kind === hit.kind && other.title === hit.title && other.subtitle === hit.subtitle,
    );
    const order = duplicates.length > 1 ? " " + (duplicates.indexOf(hit) + 1) + "/" + duplicates.length : "";
    items.push({
      title: hit.title,
      subtitle: hit.subtitle === label ? "" : hit.subtitle,
      href: hit.href,
      icon,
      label: label + order,
    });
  }
  return items;
}

export default function Palette({ close }: { close: () => void }) {
  const router = useRouter();
  const id = useId();
  const field = useRef<HTMLInputElement>(null);
  const [value, setValue] = useState("");
  const [composing, setComposing] = useState(false);
  const [index, setIndex] = useState(0);
  const [reply, setReply] = useState<Hit[] | "failed">();
  const [attempt, setAttempt] = useState(0);
  const term = value.trim();
  const items = destinations(term, Array.isArray(reply) ? reply : []);

  function status() {
    if (composing) return "";
    if (!term) return "常用页面";
    if (reply === undefined) return "正在搜索个人内容…";
    if (items.length) return items.length + " 条结果";
    return reply === "failed" ? "" : "没有匹配的结果，换个关键词试试。";
  }

  useEffect(() => {
    if (!term || composing) return;
    const controller = new AbortController();
    const { signal } = controller;
    const timer = window.setTimeout(async () => {
      try {
        const data = await apiRequest<{ items: Hit[] }>("/search", {
          method: "POST",
          body: JSON.stringify({ query: term }),
          signal,
        });
        if (!signal.aborted) setReply(Array.isArray(data?.items) ? data.items : "failed");
      } catch {
        if (!signal.aborted) setReply("failed");
      }
    }, 220);
    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [term, composing, attempt]);

  function change(raw: string) {
    const next = Array.from(raw).slice(0, 80).join("");
    setValue(next);
    if (next.trim() !== term) {
      setIndex(0);
      setReply(undefined);
    }
  }

  function go(href: string) {
    close();
    if (canLeavePage()) router.push(href);
  }

  function navigate(event: KeyboardEvent) {
    if (composing || event.nativeEvent.isComposing) {
      event.stopPropagation();
      return;
    }
    if (!items.length) return;
    const typing = event.target === field.current;
    if (typing && event.key === "Enter") {
      event.preventDefault();
      go(items[index].href);
      return;
    }
    if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
    event.preventDefault();
    const next = (index + (event.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
    setIndex(next);
    const button = document.getElementById(id + "-" + next);
    if (!typing) button?.focus();
    button?.scrollIntoView?.({ block: "nearest" });
  }

  return (
    <Dialog title="快速前往" onClose={close}>
      <input
        ref={field}
        type="search"
        data-initial-focus
        autoComplete="off"
        maxLength={80}
        placeholder="查找页面、简历、岗位、资料、考点或日程"
        aria-label="搜索页面与功能"
        aria-describedby={id + "-hint"}
        aria-controls={id}
        aria-activedescendant={items.length ? id + "-" + index : undefined}
        value={value}
        onChange={(e) => change(e.target.value)}
        onCompositionStart={() => {
          setComposing(true);
          setIndex(0);
          setReply(undefined);
        }}
        onCompositionEnd={(e) => {
          setComposing(false);
          change(e.currentTarget.value);
        }}
        onKeyDown={navigate}
      />
      <div className={css.searchInfo}>
        <span role="status">{status()}</span>
        <span id={id + "-hint"}>↑ ↓ 选择，回车打开</span>
      </div>
      {reply === "failed" && (
        <Notice
          retry={() => {
            setReply(undefined);
            setAttempt((n) => n + 1);
            field.current?.focus();
          }}
        >
          个人内容搜索失败，仍可查找页面。
        </Notice>
      )}
      <div
        key={term}
        role="toolbar"
        aria-orientation="vertical"
        aria-label="搜索结果"
        className={css.results}
        id={id}
        onKeyDown={navigate}
      >
        {items.map(({ title, subtitle, href, icon: Icon, label }, i) => (
          <button
            key={href}
            type="button"
            id={id + "-" + i}
            aria-current={index === i ? "true" : undefined}
            tabIndex={index === i ? 0 : -1}
            onFocus={() => setIndex(i)}
            onClick={() => go(href)}
          >
            <Icon size={18} aria-hidden />
            <span className={css.resultText}>
              {title}
              {subtitle && <small>{subtitle}</small>}
            </span>
            {label ? <small>{label}</small> : <ArrowUpRight size={16} aria-hidden />}
          </button>
        ))}
      </div>
    </Dialog>
  );
}
