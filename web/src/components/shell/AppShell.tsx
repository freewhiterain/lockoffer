"use client";
import { useEffect, useRef, useState, type ReactNode } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  ArrowUpRight,
  ChevronDown,
  ChevronRight,
  LogOut,
  Menu,
  Search,
  Settings,
} from "lucide-react";
import { Brand } from "@/components/Flight";
import { Dialog, Loading } from "@/components/kit";
import { clearAuthSession, loadAuthSession, type AuthUser } from "@/lib/auth";
import { apiRequest } from "@/lib/api";
import { account, groups, shortcuts } from "./links";
import { canLeavePage } from "./useLeaveGuard";
import css from "./shell.module.css";

function Palette({ close }: { close: () => void }) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [index, setIndex] = useState(0);
  const items = shortcuts.filter(([name, href]) =>
    (name + " " + href).toLowerCase().includes(query.trim().toLowerCase()),
  );
  const go = (href: string) => {
    close();
    if (canLeavePage()) router.push(href);
  };
  return (
    <Dialog title="快速前往" onClose={close}>
      <input
        type="search"
        data-initial-focus
        autoComplete="off"
        placeholder="搜索页面与功能"
        aria-label="搜索页面与功能"
        value={query}
        onChange={(e) => {
          setIndex(0);
          setQuery(e.target.value);
        }}
        onKeyDown={(e) => {
          if (!items.length || e.nativeEvent.isComposing) return;
          if (e.key === "Enter") go(items[index][1]);
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            const next =
              (index + (e.key === "ArrowDown" ? 1 : -1) + items.length) %
              items.length;
            setIndex(next);
            document
              .getElementById("jump-" + next)
              ?.scrollIntoView?.({ block: "nearest" });
          }
        }}
      />
      <div className={css.results}>
        {items.map(([name, href, Icon], i) => (
          <button
            key={href}
            type="button"
            id={"jump-" + i}
            data-current={index === i}
            onClick={() => go(href)}
          >
            <Icon size={18} />
            {name}
            <ArrowUpRight size={16} />
          </button>
        ))}
        {!items.length && (
          <p className="empty">没有匹配的页面，试试“面试”或“简历”。</p>
        )}
      </div>
    </Dialog>
  );
}

export default function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter(),
    path = usePathname();
  const [user, setUser] = useState<AuthUser | null>(null);
  const [layer, setLayer] = useState<"menu" | "search" | "nav" | null>(null);
  const close = () => setLayer(null);
  const panel = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const label =
    shortcuts.find(([, href]) => href === path)?.[0] ??
    (path.startsWith("/settings")
      ? "个人设置"
      : path.startsWith("/sprint")
        ? "面试冲刺"
        : path.endsWith("/report")
          ? "面试报告"
          : path.startsWith("/resumes/")
            ? "简历编辑"
            : "面试现场");
  useEffect(() => {
    const sync = () => {
      const session = loadAuthSession();
      setUser(session?.user ?? null);
      if (!session) router.replace("/login");
    };
    sync();
    window.addEventListener("lockoffer:expired", sync);
    window.addEventListener("lockoffer:profile", sync);
    return () => {
      window.removeEventListener("lockoffer:expired", sync);
      window.removeEventListener("lockoffer:profile", sync);
    };
  }, [router]);
  useEffect(() => {
    close();
  }, [path]);
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.key.toLowerCase() === "k" &&
        (e.ctrlKey || e.metaKey) &&
        (!document.querySelector("dialog[open]") || layer === "search")
      ) {
        e.preventDefault();
        setLayer(layer === "search" ? null : "search");
      }
      if (e.key === "Escape" && layer) {
        close();
        if (layer === "menu") trigger.current?.focus();
      }
    }
    function outside(e: PointerEvent) {
      if (layer === "menu" && !panel.current?.contains(e.target as Node))
        close();
    }
    document.addEventListener("keydown", key);
    document.addEventListener("pointerdown", outside);
    return () => {
      document.removeEventListener("keydown", key);
      document.removeEventListener("pointerdown", outside);
    };
  }, [layer]);
  async function logout() {
    close();
    if (!canLeavePage()) return;
    try {
      await apiRequest("/auth/logout", { method: "POST" });
    } catch {
      /* Always clear this browser's session. */
    } finally {
      clearAuthSession();
      setUser(null);
      router.replace("/login");
    }
  }
  if (!user) return <Loading />;
  const nav = (
    <nav aria-label="主导航" className={css.nav}>
      {groups.map((group) => (
        <section key={group.title}>
          <h2>{group.title}</h2>
          {group.items.map(([name, href, Icon]) => (
            <Link
              key={href}
              href={href}
              onClick={close}
              aria-current={
                path === href || path.startsWith(href + "/")
                  ? "page"
                  : undefined
              }
            >
              <Icon size={18} />
              {name}
            </Link>
          ))}
        </section>
      ))}
      <Link
        href="/settings"
        aria-current={path === "/settings" ? "page" : undefined}
        onClick={close}
      >
        <Settings size={18} />
        个人设置
      </Link>
    </nav>
  );
  const name = user.name || user.email;
  return (
    <div className={css.frame}>
      <a className={css.skip} href="#content">
        跳到主要内容
      </a>
      <aside className={css.rail}>
        <Brand />
        {nav}
      </aside>
      <div className={css.content}>
        <header className={css.bar}>
          <button
            className={css.burger}
            onClick={() => setLayer("nav")}
            aria-label="打开主导航"
          >
            <Menu size={21} />
          </button>
          <div className={css.crumb}>
            <Link href="/dashboard">工作台</Link>
            <ChevronRight size={15} />
            <strong>{label}</strong>
          </div>
          <button
            className={css.search}
            onClick={() => setLayer("search")}
            aria-label="快速查找"
          >
            <Search size={16} />
            <span>搜索功能</span>
            <kbd>Ctrl K</kbd>
          </button>
          <div
            ref={panel}
            className={css.account}
            onBlur={(e) => {
              if (
                layer === "menu" &&
                e.relatedTarget &&
                !e.currentTarget.contains(e.relatedTarget)
              )
                close();
            }}
          >
            <button
              ref={trigger}
              className={css.person}
              aria-label="打开账号与个人设置菜单"
              aria-expanded={layer === "menu"}
              aria-haspopup="menu"
              onClick={() => setLayer(layer === "menu" ? null : "menu")}
            >
              <b>{Array.from(name)[0]}</b>
              <span>{name}</span>
              <ChevronDown size={15} />
            </button>
            {layer === "menu" && (
              <div
                role="menu"
                className={css.pop}
                onKeyDown={(e) => {
                  if (!["ArrowUp", "ArrowDown"].includes(e.key)) return;
                  e.preventDefault();
                  const list = Array.from(
                    e.currentTarget.querySelectorAll<HTMLElement>(
                      '[role="menuitem"]',
                    ),
                  );
                  list[
                    (list.indexOf(document.activeElement as HTMLElement) +
                      (e.key === "ArrowDown" ? 1 : -1) +
                      list.length) %
                      list.length
                  ]?.focus();
                }}
              >
                <div>
                  <strong>{name}</strong>
                  <p className="muted">{user.email}</p>
                </div>
                {account.map(([n, h, I]) => (
                  <Link href={h} key={h} role="menuitem" onClick={close}>
                    <I size={17} />
                    {n}
                  </Link>
                ))}
                <button role="menuitem" onClick={logout}>
                  <LogOut size={17} />
                  退出登录
                </button>
              </div>
            )}
          </div>
        </header>
        <main id="content" tabIndex={-1} className={css.main}>
          {children}
        </main>
      </div>
      {layer === "search" && <Palette close={close} />}
      {layer === "nav" && (
        <Dialog title="LockOffer" onClose={close}>
          {nav}
        </Dialog>
      )}
    </div>
  );
}
