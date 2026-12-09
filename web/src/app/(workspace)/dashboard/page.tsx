"use client";

import { AlertCircle, ArrowUpRight, CalendarClock, ChevronRight, CircleHelp, GraduationCap, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import React, { useEffect, useState } from "react";

import { KnowledgeCompass } from "@/components/graph/KnowledgeCompass";
import { NodeInspectorDrawer } from "@/components/graph/NodeInspectorDrawer";
import { ApiError, apiRequest } from "@/lib/api";
import { clearAuthSession, loadAuthSession } from "@/lib/auth";
import type { DashboardOverview, KnowledgeGraph, KnowledgeNodeDetail } from "@/lib/dashboard";

const quickCardOrder = ["schedule", "interviews", "resumes", "board", "library"];
const quickCardIcons: Record<string, typeof CalendarClock> = {
  schedule: CalendarClock,
  interviews: TrendingUp,
  resumes: GraduationCap,
  board: ChevronRight,
  library: CircleHelp,
};

function formatTimelineDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "最近";
  return new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(date);
}

export default function DashboardPage() {
  const router = useRouter();
  const [overview, setOverview] = useState<DashboardOverview | null>(null);
  const [graph, setGraph] = useState<KnowledgeGraph | null>(null);
  const [detail, setDetail] = useState<KnowledgeNodeDetail | null>(null);
  const [busyNode, setBusyNode] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    const session = loadAuthSession();
    if (!session?.access_token) return;
    Promise.all([
      apiRequest<DashboardOverview>("/dashboard/overview", { accessToken: session.access_token }),
      apiRequest<KnowledgeGraph>("/dashboard/graph", { accessToken: session.access_token }),
    ])
      .then(([overviewData, graphData]) => {
        if (cancelled) return;
        setOverview(overviewData);
        setGraph(graphData);
      })
      .catch((cause: unknown) => {
        if (cause instanceof ApiError && cause.status === 401) {
          clearAuthSession();
          router.replace("/login");
          return;
        }
        if (!cancelled) setError(cause instanceof Error ? cause.message : "首页数据加载失败");
      });
    return () => { cancelled = true; };
  }, [router]);

  async function openNode(topicKey: string) {
    const token = loadAuthSession()?.access_token;
    if (!token) {
      router.replace("/login");
      return;
    }
    setBusyNode(true);
    setError("");
    try {
      const result = await apiRequest<KnowledgeNodeDetail>(
        `/dashboard/graph/node/${encodeURIComponent(topicKey)}`,
        { accessToken: token },
      );
      setDetail(result);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "能力详情暂时不可用");
    } finally {
      setBusyNode(false);
    }
  }

  if (!overview || !graph) {
    return (
      <div className="dashboard-loading" role={error ? "alert" : "status"}>
        {error ? <><AlertCircle size={17} />{error}</> : "正在整理你的准备记录…"}
      </div>
    );
  }

  const latestScore = overview.quick_cards.interviews?.summary.match(/(\d+)\s*分/)?.[1] ?? "—";
  const openGapCount = graph.summary.at_risk + graph.summary.gap;

  return (
    <div className="deck-page">
      {error && <div className="dashboard-inline-error" role="alert"><AlertCircle size={15} />{error}</div>}

      <div className="deck-split-grid">
        {/* Left Primary Stage (68%): Focus Action Strip + Wide 3-Column Knowledge Compass */}
        <div className="deck-primary-stage">
          <section aria-labelledby="dashboard-title" className="deck-focus-banner">
            <div className="deck-focus-copy">
              <h1 id="dashboard-title">{overview.headline.title}</h1>
              <p className="deck-focus-sub">{overview.headline.subtitle}</p>
              <div className="deck-focus-actions">
                <Link className="button button-primary" href={overview.headline.primary_cta.href}>
                  {overview.headline.primary_cta.label}<ArrowUpRight size={15} />
                </Link>
                <Link className="deck-secondary-link" href={overview.headline.secondary_cta.href}>
                  {overview.headline.secondary_cta.label}<ChevronRight size={14} />
                </Link>
              </div>
            </div>
            <div aria-label="近期准备指标" className="deck-metrics-strip">
              <div className="deck-metric-cell">
                <span>已熟练</span>
                <strong className="is-mastered">{graph.summary.mastered}</strong>
              </div>
              <div className="deck-metric-cell">
                <span>待补强</span>
                <strong className="is-warning">{openGapCount}</strong>
              </div>
              <div className="deck-metric-cell">
                <span>最近得分</span>
                <strong>{latestScore}</strong>
              </div>
            </div>
          </section>

          <section className="deck-compass-stage">
            <KnowledgeCompass graph={graph} onNodeSelect={openNode} />
            {busyNode && <span className="graph-detail-loading" role="status">正在载入证据…</span>}
          </section>
        </div>

        {/* Right Inspector Rail (32%): Recent Activity Feed + Compact Quick-Launch Dock */}
        <aside className="deck-right-rail">
          <section aria-labelledby="timeline-title" className="deck-rail-card deck-timeline-card">
            <div className="deck-rail-head">
              <h2 id="timeline-title">最近进展</h2>
              <Link aria-label="查看全部进展" href="/interviews">全部记录 <ArrowUpRight size={13} /></Link>
            </div>
            {overview.timeline.length ? (
              <ol className="activity-timeline">
                {overview.timeline.map((item) => (
                  <li className={`timeline-item kind-${item.kind}`} key={item.id}>
                    <span aria-hidden="true" className="timeline-marker" />
                    <time>{formatTimelineDate(item.occurred_at)}</time>
                    <Link href={item.href}><strong>{item.title}</strong><span>{item.detail}</span></Link>
                  </li>
                ))}
              </ol>
            ) : (
              <div className="timeline-empty">
                <strong>你的第一条进展还在路上</strong>
                <p>完成一次练习后，这里会留下复盘记录。</p>
                <Link href="/interviews">开始模拟面试 <ArrowUpRight size={13} /></Link>
              </div>
            )}
            <div className="timeline-open-issues">
              <span className="issue-count-icon"><CircleHelp size={14} /></span>
              <span>仍有 <strong>{overview.open_issues_count}</strong> 条待处理提示</span>
              <Link href="/settings">去处理</Link>
            </div>
          </section>

          <section aria-label="快捷工作台入口" className="deck-rail-card deck-dock-card">
            <div className="deck-rail-head">
              <h2>快捷入口</h2>
            </div>
            <div className="deck-dock-list">
              {quickCardOrder.map((key) => {
                const card = overview.quick_cards[key];
                if (!card) return null;
                const Icon = quickCardIcons[key] ?? CircleHelp;
                return (
                  <Link className="deck-dock-row" href={card.href} key={key}>
                    <span className="deck-dock-icon"><Icon size={15} strokeWidth={1.85} /></span>
                    <span className="deck-dock-copy">
                      <strong>{card.label}</strong>
                      <small>{card.summary}</small>
                    </span>
                    <ArrowUpRight aria-hidden="true" className="deck-dock-arrow" size={14} />
                  </Link>
                );
              })}
            </div>
          </section>
        </aside>
      </div>

      <NodeInspectorDrawer detail={detail} onClose={() => setDetail(null)} />
    </div>
  );
}
