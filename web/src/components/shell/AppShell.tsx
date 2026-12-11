"use client";

import {
  AudioLines,
  BookOpen,
  BookOpenCheck,
  BriefcaseBusiness,
  CalendarDays,
  ChevronDown,
  Columns3,
  Cpu,
  Database,
  FileText,
  LayoutDashboard,
  LayoutTemplate,
  LogOut,
  Menu,
  MessageSquare,
  Mic2,
  Scale,
  Search,
  ShieldAlert,
  Sparkles,
  UserCog,
  X,
} from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import React, { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { clearAuthSession, loadAuthSession, type AuthSession } from "@/lib/auth";
import type { DashboardOverview } from "@/lib/types";

interface NavItem {
  label: string;
  href: string;
  icon: typeof LayoutDashboard;
  keywords: string;
}

interface NavSection {
  title: string;
  items: NavItem[];
}

const NAV_SECTIONS: NavSection[] = [
  {
    title: "工作台",
    items: [
      { label: "总览罗盘", href: "/dashboard", icon: LayoutDashboard, keywords: "首页 能力 图谱 概览" },
    ],
  },
  {
    title: "准备工坊",
    items: [
      { label: "我的简历", href: "/resumes", icon: FileText, keywords: "简历 编辑 导出 PDF" },
      { label: "简历模板", href: "/templates", icon: LayoutTemplate, keywords: "模板 版式 A4" },
      { label: "精修题库", href: "/question-bank", icon: BookOpenCheck, keywords: "题库 面试题 八股" },
      { label: "模拟面试", href: "/interviews", icon: Mic2, keywords: "模拟 语音 练习 追问" },
      { label: "录音复盘", href: "/reviews", icon: Sparkles, keywords: "录音 转写 复盘 音频" },
    ],
  },
  {
    title: "求职管线",
    items: [
      { label: "JD 收件箱", href: "/jobs", icon: BriefcaseBusiness, keywords: "岗位 职位 解析 JD" },
      { label: "投递看板", href: "/board", icon: Columns3, keywords: "投递 流程 漏斗 看板" },
      { label: "面试日程", href: "/schedule", icon: CalendarDays, keywords: "日历 时间 提醒 日程" },
      { label: "Offer 对比", href: "/offers", icon: Scale, keywords: "offer 薪资 总包 谈薪" },
    ],
  },
  {
    title: "知识与 AI",
    items: [
      { label: "资料库", href: "/library", icon: BookOpen, keywords: "文档 笔记 系统知识库 RAG" },
      { label: "AI 搭档", href: "/chat", icon: MessageSquare, keywords: "对话 聊天 辅导 助手" },
    ],
  },
];

const ALL_NAV_ITEMS: NavItem[] = [
  ...NAV_SECTIONS.flatMap((section) => section.items),
  { label: "个人资料与目标", href: "/settings?tab=profile", icon: UserCog, keywords: "账号 昵称 岗位 职级" },
  { label: "AI 模型配置", href: "/settings?tab=models", icon: Cpu, keywords: "模型 OpenAI DeepSeek API" },
  { label: "语音引擎设置", href: "/settings?tab=speech", icon: AudioLines, keywords: "语音 ASR TTS Edge SenseVoice" },
  { label: "记忆来源审计", href: "/settings?tab=memory", icon: Database, keywords: "长期记忆 证据 溯源" },
  { label: "问题清单追踪", href: "/settings?tab=issues", icon: ShieldAlert, keywords: "薄弱点 缺口 问题" },
];

const USER_MENU_LINKS = [
  { label: "个人资料与目标", href: "/settings?tab=profile", icon: UserCog },
  { label: "AI 模型配置中心", href: "/settings?tab=models", icon: Cpu },
  { label: "语音引擎设置", href: "/settings?tab=speech", icon: AudioLines },
  { label: "记忆来源与审计", href: "/settings?tab=memory", icon: Database },
  { label: "问题清单追踪", href: "/settings?tab=issues", icon: ShieldAlert },
];

export function BrandMark() {
  return (
    <span aria-hidden="true" className="inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg bg-slate-900">
      <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24">
        <path d="M12 3.5 19.5 12 12 20.5 4.5 12 12 3.5Z" stroke="white" strokeWidth="1.75" />
        <circle cx="12" cy="12" fill="#2dd4bf" r="2.5" />
      </svg>
    </span>
  );
}

function pageTitleFromPath(pathname: string): string {
  if (pathname.startsWith("/settings")) return "个人与工作台设置";
  if (pathname.startsWith("/sprint/")) return "48h 临考突击包";
  if (pathname.startsWith("/reviews/upload")) return "上传面试录音";
  if (pathname.startsWith("/interviews/") && pathname.endsWith("/report")) return "面试复盘报告";
  if (pathname.startsWith("/interviews/")) return "模拟面试间";
  if (pathname.startsWith("/resumes/new")) return "新建简历";
  if (pathname.startsWith("/resumes/")) return "简历工坊";
  const matched = NAV_SECTIONS.flatMap((s) => s.items).find(
    (item) => pathname === item.href || pathname.startsWith(`${item.href}/`),
  );
  return matched?.label ?? "LockOffer";
}

export default function AppShell({ children }: { children: ReactNode }) {
  const router = useRouter();
  const pathname = usePathname();
  const [session, setSession] = useState<AuthSession | null>(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [paletteOpen, setPaletteOpen] = useState(false);
  const [paletteQuery, setPaletteQuery] = useState("");
  const [userMenuOpen, setUserMenuOpen] = useState(false);
  const [logoutBusy, setLogoutBusy] = useState(false);
  const userMenuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    let cancelled = false;
    const saved = loadAuthSession();
    if (!saved) {
      router.replace("/login");
      setAuthChecked(true);
      return () => {
        cancelled = true;
      };
    }
    setSession(saved);
    setAuthChecked(true);
    void apiRequest<DashboardOverview>("/dashboard/overview", { accessToken: saved.access_token })
      .then((data) => {
        if (!cancelled) setOverview(data);
      })
      .catch((cause: unknown) => {
        if (cause instanceof ApiError && cause.status === 401) {
          clearAuthSession();
          router.replace("/login");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [router]);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        setPaletteOpen(true);
        setPaletteQuery("");
      }
      if (event.key === "Escape") {
        setPaletteOpen(false);
        setUserMenuOpen(false);
        setMobileOpen(false);
      }
    };
    const onMouseDown = (event: MouseEvent) => {
      if (userMenuRef.current && !userMenuRef.current.contains(event.target as Node)) {
        setUserMenuOpen(false);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    document.addEventListener("mousedown", onMouseDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("mousedown", onMouseDown);
    };
  }, []);

  const navigate = useCallback(
    (href: string) => {
      setMobileOpen(false);
      setPaletteOpen(false);
      setUserMenuOpen(false);
      router.push(href);
    },
    [router],
  );

  async function handleLogout() {
    if (logoutBusy) return;
    setLogoutBusy(true);
    try {
      if (session?.access_token) {
        await apiRequest("/auth/logout", {
          method: "POST",
          accessToken: session.access_token,
        }).catch(() => null);
      }
    } finally {
      clearAuthSession();
      setLogoutBusy(false);
      router.replace("/login");
    }
  }

  const paletteMatches = useMemo(() => {
    const q = paletteQuery.trim().toLowerCase();
    if (!q) return ALL_NAV_ITEMS;
    return ALL_NAV_ITEMS.filter((item) =>
      `${item.label} ${item.keywords}`.toLowerCase().includes(q),
    );
  }, [paletteQuery]);

  if (!authChecked || !session) {
    return (
      <main className="flex min-h-screen items-center justify-center bg-[#f6f7f9] text-sm text-slate-500" role="status">
        正在进入 LockOffer 工作台…
      </main>
    );
  }

  const urgent = overview?.urgent_interview;
  const currentTitle = pageTitleFromPath(pathname);
  const avatarChar = (session.user.name || "我").slice(0, 1);

  const sidebarNav = (
    <div className="flex h-full flex-col">
      <div className="flex h-14 shrink-0 items-center justify-between border-b border-slate-200/80 px-4">
        <Link
          className="inline-flex items-center gap-2.5 text-[15px] font-bold tracking-tight text-slate-900"
          href="/dashboard"
          onClick={() => setMobileOpen(false)}
        >
          <BrandMark />
          <span>LockOffer</span>
        </Link>
        <button
          aria-label="关闭侧边栏"
          className="flex h-8 w-8 items-center justify-center rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-700 lg:hidden"
          onClick={() => setMobileOpen(false)}
          type="button"
        >
          <X size={16} />
        </button>
      </div>

      <nav aria-label="主导航" className="flex-1 space-y-5 overflow-y-auto px-3 py-4">
        {NAV_SECTIONS.map((section) => (
          <div key={section.title}>
            <div className="mb-1.5 px-2.5 text-[11px] font-medium text-slate-400">{section.title}</div>
            <div className="space-y-0.5">
              {section.items.map((item) => {
                const Icon = item.icon;
                const active = pathname === item.href || pathname.startsWith(`${item.href}/`);
                return (
                  <Link
                    aria-current={active ? "page" : undefined}
                    className={`flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-[13.5px] font-medium transition-colors ${
                      active
                        ? "bg-teal-50 text-teal-800"
                        : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                    }`}
                    href={item.href}
                    key={item.href}
                    onClick={() => setMobileOpen(false)}
                  >
                    <Icon className={active ? "text-teal-600" : "text-slate-400"} size={16} strokeWidth={1.9} />
                    <span className="truncate">{item.label}</span>
                  </Link>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
    </div>
  );

  return (
    <div className="flex h-screen w-full overflow-hidden bg-[#f6f7f9] text-slate-900">
      {/* Desktop Slim Sidebar */}
      <aside className="no-print hidden w-[220px] shrink-0 border-r border-slate-200/80 bg-white lg:block">
        {sidebarNav}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div
          className="no-print fixed inset-0 z-50 flex bg-slate-950/40 backdrop-blur-[1px] lg:hidden"
          onClick={() => setMobileOpen(false)}
        >
          <aside
            className="h-full w-64 border-r border-slate-200 bg-white shadow-xl"
            onClick={(event) => event.stopPropagation()}
          >
            {sidebarNav}
          </aside>
        </div>
      )}

      {/* Main Column */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Clean Single-Row 56px Top Utility Bar */}
        <header className="no-print relative z-30 flex h-14 shrink-0 items-center justify-between gap-3 border-b border-slate-200/80 bg-white/95 px-4 backdrop-blur lg:px-6">
          <div className="flex min-w-0 items-center gap-2.5">
            <button
              aria-label="打开导航菜单"
              className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 lg:hidden"
              onClick={() => setMobileOpen(true)}
              type="button"
            >
              <Menu size={17} />
            </button>
            <h1 className="truncate text-[15px] font-semibold text-slate-900">{currentTitle}</h1>
          </div>

          <div className="flex shrink-0 items-center gap-2.5">
            <button
              aria-label="打开快速跳转"
              className="inline-flex h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-lg border border-slate-200 bg-slate-50/80 px-2.5 text-xs font-medium text-slate-500 transition-colors hover:border-slate-300 hover:bg-white hover:text-slate-900 sm:px-3"
              onClick={() => {
                setPaletteQuery("");
                setPaletteOpen(true);
              }}
              type="button"
            >
              <Search size={14} />
              <span className="hidden sm:inline">快速跳转</span>
              <kbd className="hidden rounded border border-slate-200 bg-white px-1.5 py-0.5 font-mono text-[10px] text-slate-400 md:inline">
                Ctrl K
              </kbd>
            </button>

            {urgent && urgent.hours_left <= 72 && (
              <Link
                className="hidden h-8.5 max-w-[210px] shrink-0 items-center gap-1.5 truncate whitespace-nowrap rounded-full border border-amber-200 bg-amber-50 px-3 text-xs font-semibold text-amber-800 transition-colors hover:bg-amber-100 md:inline-flex"
                href={urgent.sprint_href}
              >
                <span className="h-1.5 w-1.5 shrink-0 rounded-full bg-amber-500" />
                <span className="truncate">
                  {urgent.company ?? urgent.title} · {urgent.hours_left}h 突击包
                </span>
              </Link>
            )}

            {/* Clickable User Account & Personal Settings Menu */}
            <div className="relative" ref={userMenuRef}>
              <button
                aria-expanded={userMenuOpen}
                aria-haspopup="menu"
                aria-label="打开账号与个人设置菜单"
                className={`inline-flex h-9 shrink-0 items-center gap-2 whitespace-nowrap rounded-full border pl-1.5 pr-2.5 text-xs font-medium transition-colors ${
                  pathname.startsWith("/settings") || userMenuOpen
                    ? "border-teal-300 bg-teal-50/70 text-teal-900"
                    : "border-slate-200 bg-white text-slate-700 hover:border-slate-300 hover:bg-slate-50"
                }`}
                onClick={() => setUserMenuOpen((prev) => !prev)}
                type="button"
              >
                <span className="inline-flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-900 text-[11px] font-semibold text-white">
                  {avatarChar}
                </span>
                <span className="hidden max-w-[96px] truncate sm:inline">{session.user.name}</span>
                <ChevronDown
                  className={`text-slate-400 transition-transform ${userMenuOpen ? "rotate-180 text-teal-600" : ""}`}
                  size={13}
                />
              </button>

              {userMenuOpen && (
                <div
                  aria-label="账号与个人设置"
                  className="absolute right-0 top-full z-50 mt-2 w-60 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xl shadow-slate-900/10"
                  role="menu"
                >
                  <div className="flex items-center gap-2.5 border-b border-slate-100 px-4 py-3">
                    <span className="inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-slate-900 text-sm font-semibold text-white">
                      {avatarChar}
                    </span>
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-slate-900">{session.user.name}</p>
                      <p className="truncate text-xs text-slate-500">{session.user.email}</p>
                    </div>
                  </div>
                  <div className="p-1.5">
                    {USER_MENU_LINKS.map((item) => {
                      const Icon = item.icon;
                      return (
                        <button
                          className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 hover:text-slate-900"
                          key={item.href}
                          onClick={() => navigate(item.href)}
                          role="menuitem"
                          type="button"
                        >
                          <Icon className="shrink-0 text-slate-400" size={15} />
                          <span>{item.label}</span>
                        </button>
                      );
                    })}
                  </div>
                  <div className="border-t border-slate-100 p-1.5">
                    <button
                      aria-label="退出登录"
                      className="flex w-full items-center gap-2.5 rounded-lg px-3 py-2 text-left text-xs font-medium text-rose-600 transition-colors hover:bg-rose-50"
                      disabled={logoutBusy}
                      onClick={() => void handleLogout()}
                      role="menuitem"
                      type="button"
                    >
                      <LogOut size={15} />
                      <span>{logoutBusy ? "正在退出…" : "退出登录"}</span>
                    </button>
                  </div>
                </div>
              )}
            </div>
          </div>
        </header>

        {/* Scrollable Content Region */}
        <main className="relative z-0 min-h-0 flex-1 overflow-y-auto px-4 py-4 lg:px-6 lg:py-5">
          <div className="mx-auto h-full max-w-[1360px]">{children}</div>
        </main>
      </div>

      {/* Ctrl+K Command Palette */}
      {paletteOpen && (
        <div
          className="fixed inset-0 z-50 flex items-start justify-center bg-slate-950/40 px-4 pt-24 backdrop-blur-[2px]"
          onClick={() => setPaletteOpen(false)}
        >
          <section
            aria-label="快速跳转"
            aria-modal="true"
            className="w-full max-w-lg overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl"
            onClick={(event) => event.stopPropagation()}
            role="dialog"
          >
            <div className="flex items-center gap-2.5 border-b border-slate-100 px-4 py-3">
              <Search className="shrink-0 text-slate-400" size={16} />
              <input
                aria-label="搜索页面与功能"
                autoFocus
                className="w-full bg-transparent text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none"
                onChange={(event) => setPaletteQuery(event.target.value)}
                placeholder="输入页面名称、题库、模型设置、语音引擎…"
                role="searchbox"
                value={paletteQuery}
              />
              <button
                className="rounded-md border border-slate-200 px-1.5 py-0.5 font-mono text-[10px] text-slate-500 hover:bg-slate-50"
                onClick={() => setPaletteOpen(false)}
                type="button"
              >
                Esc
              </button>
            </div>
            <div className="max-h-80 overflow-y-auto p-2">
              {paletteMatches.length > 0 ? (
                paletteMatches.map((item) => {
                  const Icon = item.icon;
                  return (
                    <button
                      className="flex w-full items-center justify-between gap-2 rounded-lg px-3 py-2 text-left text-sm text-slate-700 transition-colors hover:bg-teal-50 hover:text-teal-900"
                      key={item.href}
                      onClick={() => navigate(item.href)}
                      type="button"
                    >
                      <span className="flex items-center gap-2.5">
                        <Icon className="text-slate-400" size={15} />
                        {item.label}
                      </span>
                      <span className="font-mono text-xs text-slate-400">↵</span>
                    </button>
                  );
                })
              ) : (
                <p className="px-3 py-6 text-center text-xs text-slate-400">没有匹配的页面或设置项</p>
              )}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
