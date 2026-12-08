"use client";

import {
  BookOpen,
  BriefcaseBusiness,
  CalendarDays,
  Command,
  FileText,
  LayoutDashboard,
  LogOut,
  Menu,
  Mic2,
  Search,
  Settings2,
  Sparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import type { DashboardOverview } from "@/lib/dashboard";
import { clearAuthSession, loadAuthSession, type AuthSession } from "@/lib/auth";

interface NavItem {
  label: string;
  href: string;
  icon: typeof LayoutDashboard;
  keywords: string;
}

const primaryItems: NavItem[] = [
  { label: "总览罗盘", href: "/dashboard", icon: LayoutDashboard, keywords: "首页 能力 图谱" },
  { label: "我的简历", href: "/resumes", icon: FileText, keywords: "简历 模板 经历" },
  { label: "模拟面试", href: "/interviews", icon: Mic2, keywords: "练习 语音 问答" },
  { label: "录音复盘", href: "/reviews", icon: Sparkles, keywords: "录音 转写 复盘" },
];

const workItems: NavItem[] = [
  { label: "JD 收件箱", href: "/jobs", icon: BriefcaseBusiness, keywords: "岗位 JD 职位" },
  { label: "投递看板", href: "/board", icon: BriefcaseBusiness, keywords: "投递 申请" },
  { label: "面试日程", href: "/schedule", icon: CalendarDays, keywords: "日历 时间 面试" },
  { label: "资料库", href: "/library", icon: BookOpen, keywords: "资料 文档 笔记" },
  { label: "AI 搭档", href: "/assistant", icon: Command, keywords: "聊天 助手" },
];

const commandItems = [...primaryItems, ...workItems];

function CommandPalette({
  open,
  onClose,
  onNavigate,
}: {
  open: boolean;
  onClose: () => void;
  onNavigate: (href: string) => void;
}) {
  const [query, setQuery] = useState("");
  const matches = useMemo(() => {
    const normalized = query.trim().toLocaleLowerCase();
    if (!normalized) return commandItems;
    return commandItems.filter((item) =>
      `${item.label} ${item.keywords}`.toLocaleLowerCase().includes(normalized),
    );
  }, [query]);

  useEffect(() => {
    if (open) setQuery("");
  }, [open]);

  if (!open) return null;
  return (
    <div className="command-backdrop" onClick={onClose}>
      <section
        aria-label="快速跳转"
        aria-modal="true"
        className="command-palette"
        onClick={(event) => event.stopPropagation()}
        role="dialog"
      >
        <div className="command-search-row">
          <Search size={17} />
          <input
            aria-label="搜索页面与内容"
            autoFocus
            onChange={(event) => setQuery(event.target.value)}
            placeholder="搜索页面、简历、岗位或知识点..."
            role="searchbox"
            value={query}
          />
          <button aria-label="关闭快速跳转" onClick={onClose} type="button">Esc</button>
        </div>
        <p className="command-section-label">快速前往</p>
        <div className="command-results">
          {matches.length ? matches.map((item) => {
            const Icon = item.icon;
            return (
              <button key={item.href} onClick={() => onNavigate(item.href)} type="button">
                <span><Icon size={15} />{item.label}</span><kbd>↵</kbd>
              </button>
            );
          }) : <p className="command-no-results">没有找到相关页面，试试“Redis”或“简历”。</p>}
        </div>
        <div className="command-footer"><span>快速跳转</span><span><kbd>Ctrl</kbd> + <kbd>K</kbd></span></div>
      </section>
    </div>
  );
}

function LockOfferMark() {
  return (
    <span aria-hidden="true" className="workspace-brand-mark">
      <svg viewBox="0 0 34 34" fill="none"><rect x="1" y="1" width="32" height="32" rx="10" fill="currentColor" opacity=".1" /><path d="m17 5 8 12-8 12-8-12 8-12Z" stroke="currentColor" strokeWidth="1.5" /><path d="m17 11 3.2 6-3.2 6-3.2-6 3.2-6Z" fill="currentColor" /></svg>
    </span>
  );
}

export default function WorkspaceLayout({ children }: Readonly<{ children: ReactNode }>) {
  const router = useRouter();
  const pathname = usePathname();
  const [session, setSession] = useState<AuthSession | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [logoutBusy, setLogoutBusy] = useState(false);

  useEffect(() => {
    let cancelled = false;
    const savedSession = loadAuthSession();
    if (!savedSession) {
      router.replace("/login");
      setAuthChecked(true);
      return () => { cancelled = true; };
    }
    setSession(savedSession);
    setAuthChecked(true);
    void apiRequest<DashboardOverview>("/dashboard/overview", {
      accessToken: savedSession.access_token,
    })
      .then((data) => {
        if (!cancelled) setOverview(data);
      })
      .catch((cause: unknown) => {
        if (cause instanceof ApiError && cause.status === 401) {
          clearAuthSession();
          router.replace("/login");
        }
      });
    return () => { cancelled = true; };
  }, [router]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen(true);
      }
      if (event.key === "Escape") {
        setPaletteOpen(false);
        setDrawerOpen(false);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, []);

  const navigate = useCallback((href: string) => {
    setDrawerOpen(false);
    setPaletteOpen(false);
    router.push(href);
  }, [router]);

  async function logout() {
    if (logoutBusy) return;
    setLogoutBusy(true);
    try {
      if (session?.access_token) {
        await apiRequest("/auth/logout", {
          method: "POST",
          accessToken: session.access_token,
        });
      }
    } finally {
      clearAuthSession();
      router.replace("/login");
      setLogoutBusy(false);
    }
  }

  if (!authChecked || !session) {
    return <main className="workspace-loading" role="status">正在进入 LockOffer 工作台…</main>;
  }

  const isDashboard = pathname === "/dashboard";
  const currentTitle = commandItems.find((item) => item.href === pathname)?.label ?? "工作台";
  const urgent = overview?.urgent_interview;

  return (
    <div className="workspace-shell">
      {drawerOpen && <button aria-label="关闭导航菜单" className="workspace-mobile-backdrop" onClick={() => setDrawerOpen(false)} type="button" />}
      <aside className={drawerOpen ? "workspace-sidebar drawer-open" : "workspace-sidebar"}>
        <div className="workspace-brand-row">
          <Link className="workspace-brand" href="/dashboard"><LockOfferMark /><span>LockOffer</span></Link>
          <button aria-label="关闭导航菜单" className="sidebar-close-mobile" onClick={() => setDrawerOpen(false)} type="button"><X size={17} /></button>
        </div>
        <nav aria-label="工作台导航" className="workspace-nav">
          <p className="nav-group-label">核心准备流</p>
          {primaryItems.map((item) => <WorkspaceNavLink item={item} key={item.href} pathname={pathname} onClick={() => setDrawerOpen(false)} />)}
          <p className="nav-group-label nav-group-secondary">投递与知识</p>
          {workItems.map((item) => <WorkspaceNavLink item={item} key={item.href} pathname={pathname} onClick={() => setDrawerOpen(false)} />)}
        </nav>
        <div className="sidebar-bottom">
          <div className="sidebar-recent-label">最近准备</div>
          <div className="sidebar-recent-item"><span className="recent-dot" />Redis 持久化复测<span>2h</span></div>
          <div className="sidebar-account">
            <span className="account-avatar">{session.user.name.slice(0, 1)}</span>
            <span className="account-copy"><strong>{session.user.name}</strong><small>{session.user.target_role ?? "成长工作台"}</small></span>
            <button aria-label="退出登录" disabled={logoutBusy} onClick={() => void logout()} type="button"><LogOut size={15} /></button>
          </div>
        </div>
      </aside>

      <div className="workspace-main-column">
        <header className="workspace-topbar">
          <div className="topbar-leading">
            <button aria-label="打开导航菜单" aria-expanded={drawerOpen} className="workspace-menu-button" onClick={() => setDrawerOpen(true)} type="button"><Menu size={19} /></button>
            <div className="workspace-breadcrumb"><span>工作台</span><b>/</b><strong>{currentTitle}</strong></div>
          </div>
          <div className="topbar-actions">
            <button aria-label="打开快速跳转" className="topbar-search-button" onClick={() => setPaletteOpen(true)} type="button">
              <Search size={15} /><span>快速跳转...</span><kbd><span>Ctrl</span> K</kbd>
            </button>
            {urgent && urgent.hours_left <= 72 && (
              <Link className="sprint-pill" href={urgent.sprint_href}>
                <span className="sprint-pill-dot" />{urgent.company ?? urgent.title} · {urgent.hours_left}h · 突击包
              </Link>
            )}
            <button aria-label="工作台设置" className="topbar-settings-button" onClick={() => navigate("/settings")} type="button"><Settings2 size={16} /></button>
          </div>
        </header>
        <main className="workspace-content">{children}</main>
      </div>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onNavigate={navigate} />
    </div>
  );
}

function WorkspaceNavLink({
  item,
  pathname,
  onClick,
}: {
  item: NavItem;
  pathname: string;
  onClick: () => void;
}) {
  const Icon = item.icon;
  const active = pathname === item.href;
  return (
    <Link aria-current={active ? "page" : undefined} className={active ? "workspace-nav-link is-active" : "workspace-nav-link"} href={item.href} onClick={onClick}>
      <Icon size={17} strokeWidth={1.75} /><span>{item.label}</span>
    </Link>
  );
}
