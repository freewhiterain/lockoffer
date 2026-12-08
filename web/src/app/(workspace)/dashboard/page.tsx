"use client";

import { AlertCircle, ArrowUpRight, CalendarClock, ChevronRight, CircleHelp, GraduationCap, TrendingUp } from "lucide-react";
import Link from "next/link";
import React, { useEffect, useState } from "react";

import { KnowledgeCompass } from "@/components/graph/KnowledgeCompass";
import { NodeInspectorDrawer } from "@/components/graph/NodeInspectorDrawer";
import { ApiError, apiRequest } from "@/lib/api";
import type { DashboardOverview, KnowledgeGraph, KnowledgeNodeDetail } from "@/lib/dashboard";
import { clearAuthSession, loadAuthSession } from "@/lib/auth";
import { useRouter } from "next/navigation";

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
    <div className="dashboard-page">
      {error && <div className="dashboard-inline-error" role="alert"><AlertCircle size={15} />{error}</div>}
      <section aria-labelledby="dashboard-title" className="dashboard-story-card">
        <div className="dashboard-story-copy">
          <p className="workspace-eyebrow">你的准备，正在变成实力</p>
          <h1 id="dashboard-title">{overview.headline.title}</h1>
          <p className="dashboard-story-subtitle">{overview.headline.subtitle}</p>
          <div className="dashboard-story-actions">
            <Link className="button button-primary" href={overview.headline.primary_cta.href}>
              {overview.headline.primary_cta.label}<ArrowUpRight size={15} />
            </Link>
            <Link className="dashboard-secondary-link" href={overview.headline.secondary_cta.href}>
              {overview.headline.secondary_cta.label}<ChevronRight size={15} />
            </Link>
          </div>
        </div>
        <div aria-label="近期准备指标" className="dashboard-kpis">
          <div className="dashboard-kpi"><span>已熟练</span><strong>{graph.summary.mastered}</strong><small>个能力节点</small></div>
          <div className="dashboard-kpi kpi-warning"><span>需要加强</span><strong>{openGapCount}</strong><small>个高频考点</small></div>
          <div className="dashboard-kpi kpi-score"><span>最近练习</span><strong>{latestScore}</strong><small>分</small></div>
        </div>
      </section>

      <div className="dashboard-main-grid">
        <section aria-labelledby="timeline-title" className="dashboard-panel timeline-panel">
          <div className="dashboard-panel-heading">
            <div><p className="workspace-eyebrow">RECENT ACTIVITY</p><h2 id="timeline-title">最近进展</h2></div>
            <Link aria-label="查看全部进展" href="/interviews"><ArrowUpRight size={15} /></Link>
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
            <div className="timeline-empty"><span>◇</span><strong>你的第一条进展还在路上</strong><p>完成一次练习后，这里会留下复盘记录。</p><Link href="/interviews">开始模拟面试 <ArrowUpRight size={13} /></Link></div>
          )}
          <div className="timeline-open-issues"><span className="issue-count-icon"><CircleHelp size={14} /></span><span>仍有 <strong>{overview.open_issues_count}</strong> 条待处理提示</span><Link href="/dashboard">查看</Link></div>
        </section>

        <section className="dashboard-panel graph-panel">
          <KnowledgeCompass graph={graph} onNodeSelect={openNode} />
          {busyNode && <span className="graph-detail-loading" role="status">正在载入证据…</span>}
        </section>
      </div>

      <section aria-label="快捷工作台入口" className="quick-entry-section">
        <div className="quick-entry-heading"><div><p className="workspace-eyebrow">YOUR WORKSPACE</p><h2>准备所需，都在这里</h2></div><span>基于近期记忆的快捷入口</span></div>
        <div className="quick-entry-grid">
          {quickCardOrder.map((key, index) => {
            const card = overview.quick_cards[key];
            if (!card) return null;
            const Icon = quickCardIcons[key] ?? CircleHelp;
            return (
              <Link className="quick-entry-card" href={card.href} key={key}>
                <span className="quick-entry-icon"><Icon size={17} strokeWidth={1.8} /></span>
                <span className="quick-entry-index">0{index + 1}</span>
                <strong>{card.label}</strong>
                <span className="quick-entry-summary">{card.summary}</span>
                <ArrowUpRight aria-hidden="true" className="quick-entry-arrow" size={15} />
              </Link>
            );
          })}
        </div>
      </section>
      <NodeInspectorDrawer detail={detail} onClose={() => setDetail(null)} />
    </div>
  );
}
