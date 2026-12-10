"use client";

import {
  BookOpen,
  BriefcaseBusiness,
  BookOpenCheck,
  CalendarDays,
  ChevronDown,
  Columns3,
  Command,
  FileText,
  LayoutDashboard,
  LayoutTemplate,
  LogOut,
  Menu,
  Mic2,
  Scale,
  Search,
  Settings2,
  Sparkles,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import type { DashboardOverview } from "@/lib/dashboard";
import { clearAuthSession, loadAuthSession, type AuthSession } from "@/lib/auth";

interface NavItem {
  label: string;
  href: string;
  icon: typeof LayoutDashboard;
  keywords: string;
  group: "overview" | "prep" | "pipeline" | "knowledge";
}

interface NavGroup {
  id: NavItem["group"];
  label: string;
  defaultHref: string;
}

const NAV_GROUPS: NavGroup[] = [
  { id: "overview", label: "总览", defaultHref: "/dashboard" },
  { id: "prep", label: "准备工坊", defaultHref: "/resumes" },
  { id: "pipeline", label: "投递与决策", defaultHref: "/board" },
  { id: "knowledge", label: "知识与 AI", defaultHref: "/chat" },
];

const ALL_NAV_ITEMS: NavItem[] = [
  { label: "总览罗盘", href: "/dashboard", icon: LayoutDashboard, keywords: "首页 能力 图谱", group: "overview" },
  { label: "我的简历", href: "/resumes", icon: FileText, keywords: "简历 编辑 导出", group: "prep" },
  { label: "简历模板", href: "/templates", icon: LayoutTemplate, keywords: "模板 版式 A4", group: "prep" },
  { label: "模拟面试", href: "/interviews", icon: Mic2, keywords: "练习 语音 问答", group: "prep" },
  { label: "精修题库", href: "/question-bank", icon: BookOpenCheck, keywords: "面试 题库 题目", group: "prep" },
  { label: "录音复盘", href: "/reviews", icon: Sparkles, keywords: "录音 转写 复盘", group: "prep" },
  { label: "JD 收件箱", href: "/jobs", icon: BriefcaseBusiness, keywords: "岗位 JD 职位", group: "pipeline" },
  { label: "投递看板", href: "/board", icon: Columns3, keywords: "投递 申请 看板", group: "pipeline" },
  { label: "面试日程", href: "/schedule", icon: CalendarDays, keywords: "日历 时间 面试", group: "pipeline" },
  { label: "Offer 对比", href: "/offers", icon: Scale, keywords: "offer 总包 谈薪 对比", group: "pipeline" },
  { label: "资料库", href: "/library", icon: BookOpen, keywords: "资料 文档 笔记", group: "knowledge" },
  { label: "AI 搭档", href: "/chat", icon: Command, keywords: "聊天 助手", group: "knowledge" },
  { label: "设置与记忆", href: "/settings", icon: Settings2, keywords: "设置 模型 DeepSeek 记忆审计", group: "knowledge" },
];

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
    if (!normalized) return ALL_NAV_ITEMS;
    return ALL_NAV_ITEMS.filter((item) =>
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
    <span aria-hidden="true" className="horizon-brand-mark">
      <svg viewBox="0 0 28 28" fill="none">
        <rect x="1" y="1" width="26" height="26" rx="7" fill="#141413" />
        <path d="M14 5.5 21 14l-7 8.5L7 14l7-8.5Z" stroke="white" strokeWidth="1.6" />
        <circle cx="14" cy="14" r="2.4" fill="#60A5FA" />
      </svg>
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
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const accountMenuRef = useRef<HTMLDivElement>(null);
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
        setAccountMenuOpen(false);
      }
    };
    const onPointerDown = (event: PointerEvent) => {
      if (!accountMenuRef.current?.contains(event.target as Node)) setAccountMenuOpen(false);
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("pointerdown", onPointerDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("pointerdown", onPointerDown);
    };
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

  const isSettingsPage = pathname.startsWith("/settings");
  const activeItem = ALL_NAV_ITEMS.find(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
  );
  const activeGroupId: NavItem["group"] | null = isSettingsPage
    ? null
    : (activeItem?.group ?? (pathname.startsWith("/sprint/") ? "pipeline" : "overview"));
  const subNavItems = isSettingsPage
    ? []
    : ALL_NAV_ITEMS.filter((item) => item.group === activeGroupId && item.href !== "/settings");
  const urgent = overview?.urgent_interview;

  return (
    <div className="horizon-shell">
      <header className="horizon-header">
        <div className="horizon-header-primary">
          <div className="horizon-left">
            <button
              aria-label="打开导航菜单"
              aria-expanded={drawerOpen}
              className="horizon-mobile-trigger"
              onClick={() => setDrawerOpen((open) => !open)}
              type="button"
            >
              <Menu size={18} />
            </button>

            <Link className="horizon-brand" href="/dashboard">
              <LockOfferMark />
              <span>LockOffer</span>
            </Link>

            <span aria-hidden="true" className="horizon-divider" />

            <nav aria-label="主功能分组" className="horizon-pillar-nav">
              {NAV_GROUPS.map((group) => {
                const isCurrent = group.id === activeGroupId;
                return (
                  <Link
                    aria-current={isCurrent ? "page" : undefined}
                    className={isCurrent ? "horizon-pillar-link is-active" : "horizon-pillar-link"}
                    href={group.defaultHref}
                    key={group.id}
                  >
                    {group.label}
                  </Link>
                );
              })}
            </nav>
          </div>

          <div className="horizon-right">
            <button
              aria-label="打开快速跳转"
              className="horizon-search-pill"
              onClick={() => setPaletteOpen(true)}
              type="button"
            >
              <Search size={14} />
              <span>快速跳转</span>
              <kbd>Ctrl K</kbd>
            </button>

            {urgent && urgent.hours_left <= 72 && (
              <Link className="horizon-sprint-chip" href={urgent.sprint_href}>
                <span className="horizon-sprint-dot" />
                {urgent.company ?? urgent.title} · {urgent.hours_left}h · 突击包
              </Link>
            )}

            <div className="horizon-account-menu-wrap" ref={accountMenuRef}>
              <button aria-expanded={accountMenuOpen} aria-haspopup="menu" className="horizon-account-trigger" onClick={() => setAccountMenuOpen((open) => !open)} type="button">
                <span className="horizon-avatar">{session.user.name.slice(0, 1) || "我"}</span>
                <span className="horizon-account-name">{session.user.name}</span>
                <ChevronDown size={13} aria-hidden="true" />
              </button>
              {accountMenuOpen && <div aria-label="账户与个人设置" className="horizon-account-popover" role="menu">
                <div className="horizon-account-popover-head"><span className="horizon-avatar">{session.user.name.slice(0, 1) || "我"}</span><span><strong>{session.user.name}</strong><small>{session.user.email}</small></span></div>
                <div className="horizon-account-menu-items">
                  {[
                    ["个人资料与求职目标", "/settings?tab=profile"],
                    ["AI 模型配置中心", "/settings?tab=models"],
                    ["语音引擎设置", "/settings?tab=speech"],
                    ["记忆来源与审计", "/settings?tab=memory"],
                    ["问题清单追踪", "/settings?tab=issues"],
                  ].map(([label, href]) => <Link key={href} href={href} onClick={() => setAccountMenuOpen(false)} role="menuitem">{label}</Link>)}
                </div>
                <button aria-label="退出登录" className="horizon-account-logout" disabled={logoutBusy} onClick={() => { setAccountMenuOpen(false); void logout(); }} role="menuitem" type="button"><LogOut size={14} />退出登录</button>
              </div>}
            </div>
          </div>
        </div>

        {subNavItems.length > 1 && (
          <nav aria-label="子功能导航" className="horizon-subnav">
            <div className="horizon-subnav-inner">
              {subNavItems.map((item) => {
                const Icon = item.icon;
                const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
                return (
                  <Link
                    aria-current={active ? "page" : undefined}
                    className={active ? "horizon-subnav-link is-active" : "horizon-subnav-link"}
                    href={item.href}
                    key={item.href}
                  >
                    <Icon size={14} strokeWidth={1.85} />
                    <span>{item.label}</span>
                  </Link>
                );
              })}
            </div>
          </nav>
        )}
      </header>

      {drawerOpen && (
        <button
          aria-label="关闭导航菜单"
          className="horizon-drawer-backdrop"
          onClick={() => setDrawerOpen(false)}
          type="button"
        />
      )}
      <aside className={drawerOpen ? "horizon-mobile-drawer is-open" : "horizon-mobile-drawer"}>
        <div className="horizon-drawer-head">
          <Link className="horizon-brand" href="/dashboard" onClick={() => setDrawerOpen(false)}>
            <LockOfferMark />
            <span>LockOffer</span>
          </Link>
          <button aria-label="关闭导航菜单" onClick={() => setDrawerOpen(false)} type="button">
            <X size={17} />
          </button>
        </div>
        <nav aria-label="工作台导航" className="horizon-drawer-nav">
          {ALL_NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                aria-current={active ? "page" : undefined}
                className={active ? "horizon-drawer-link is-active" : "horizon-drawer-link"}
                href={item.href}
                key={item.href}
                onClick={() => setDrawerOpen(false)}
              >
                <Icon size={16} strokeWidth={1.8} />
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
      </aside>

      <main className="horizon-main workspace-content">{children}</main>

      <CommandPalette open={paletteOpen} onClose={() => setPaletteOpen(false)} onNavigate={navigate} />
    </div>
  );
}
