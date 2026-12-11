"use client";

import { useEffect, useRef, useState } from "react";
import * as echarts from "echarts";
import type { InterviewReportPayload } from "@/lib/types";

type Report = InterviewReportPayload["report"];
function Chart({ option, height = 280 }: { option: echarts.EChartsOption; height?: number }) {
  const element = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!element.current) return;
    const chart = echarts.init(element.current, undefined, { renderer: "canvas" });
    chart.setOption(option);
    const resize = new ResizeObserver(() => chart.resize()); resize.observe(element.current);
    return () => { resize.disconnect(); chart.dispose(); };
  }, [option]);
  return <div ref={element} style={{ height }} role="img" aria-label="面试表现图表"/>;
}

export default function ReportCharts({ report }: { report: Report }) {
  const [showTrend, setShowTrend] = useState(false);
  const topics = report.topic_radar ?? [];
  const trend = report.mastery_trend ?? [];
  const radar = report.general_abilities ?? {
    dimensions: ["表达清晰", "结构化思考", "分析判断", "专业深度", "协作影响", "反思学习"],
    current: [0, 0, 0, 0, 0, 0],
    historical_avg: [0, 0, 0, 0, 0, 0],
  };
  const topicOption: echarts.EChartsOption = {
    grid: { top: 24, left: 12, right: 14, bottom: 62, containLabel: true },
    tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
    legend: { bottom: 0, textStyle: { color: "#64748b", fontSize: 11 }, data: ["本次得分", "参考线"] },
    xAxis: { type: "category", data: topics.map((item) => item.topic_label), axisLabel: { color: "#64748b", fontSize: 10, interval: 0, rotate: topics.length > 3 ? 18 : 0 }, axisLine: { lineStyle: { color: "#e2e8f0" } } },
    yAxis: { type: "value", min: 0, max: 100, splitLine: { lineStyle: { color: "#f1f5f9" } }, axisLabel: { color: "#94a3b8" } },
    series: [
      { name: "本次得分", type: "bar", data: topics.map((item) => item.score), barMaxWidth: 30, itemStyle: { color: "#0f766e", borderRadius: [5, 5, 0, 0] } },
      { name: "参考线", type: "line", data: topics.map((item) => item.target_score), symbol: "none", lineStyle: { color: "#d6a64f", type: "dashed", width: 2 } },
    ],
  };
  const trendOption: echarts.EChartsOption = {
    grid: { top: 24, left: 12, right: 18, bottom: 34, containLabel: true },
    tooltip: { trigger: "axis" },
    xAxis: { type: "category", data: trend.map((item) => item.date), boundaryGap: false, axisLabel: { color: "#64748b" }, axisLine: { lineStyle: { color: "#e2e8f0" } } },
    yAxis: { type: "value", min: 0, max: 100, splitLine: { lineStyle: { color: "#f1f5f9" } }, axisLabel: { color: "#94a3b8" } },
    series: [{ type: "line", name: "掌握度", data: trend.map((item) => item.score), smooth: true, symbolSize: 7, lineStyle: { color: "#0f766e", width: 3 }, itemStyle: { color: "#0f766e" }, areaStyle: { color: "rgba(15,118,110,.09)" } }],
  };
  const radarOption: echarts.EChartsOption = {
    tooltip: {},
    radar: { indicator: radar.dimensions.map((name) => ({ name, max: 100 })), center: ["50%", "53%"], radius: "66%", axisName: { color: "#64748b", fontSize: 11 }, splitArea: { areaStyle: { color: ["#fff", "#f8fafc"] } }, splitLine: { lineStyle: { color: "#e2e8f0" } }, axisLine: { lineStyle: { color: "#e2e8f0" } } },
    series: [{ type: "radar", data: [
      { name: "本次表现", value: radar.current, areaStyle: { color: "rgba(15,118,110,.16)" }, lineStyle: { color: "#0f766e", width: 2 }, itemStyle: { color: "#0f766e" } },
      { name: "历史均值", value: radar.historical_avg, areaStyle: { color: "rgba(214,166,79,.08)" }, lineStyle: { color: "#d6a64f", type: "dashed" }, itemStyle: { color: "#d6a64f" } },
    ] }],
  };
  return <section className="grid gap-4 xl:grid-cols-2">
    <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm xl:col-span-2"><div className="flex flex-wrap items-center justify-between gap-2"><div><h2 className="text-sm font-semibold text-slate-900">主题掌握度</h2><p className="mt-1 text-xs text-slate-500">本次得分与建议达标线</p></div><div className="flex rounded-lg bg-slate-100 p-1"><button onClick={() => setShowTrend(false)} className={`rounded-md px-3 py-1.5 text-xs ${!showTrend ? "bg-white font-medium text-teal-800 shadow-sm" : "text-slate-500"}`}>主题得分</button><button onClick={() => setShowTrend(true)} className={`rounded-md px-3 py-1.5 text-xs ${showTrend ? "bg-white font-medium text-teal-800 shadow-sm" : "text-slate-500"}`}>掌握趋势</button></div></div><Chart option={showTrend ? trendOption : topicOption} height={300}/></article>
    <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"><div><h2 className="text-sm font-semibold text-slate-900">综合能力画像</h2><p className="mt-1 text-xs text-slate-500">六项能力与个人历史均值对照</p></div><Chart option={radarOption} height={310}/></article>
    <article className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm"><h2 className="text-sm font-semibold text-slate-900">表现摘要</h2><div className="mt-4 space-y-3">{topics.map((item) => <div key={`${item.turn_index}-${item.topic_key}`}><div className="flex items-center justify-between gap-3 text-xs"><span className="truncate text-slate-600">{item.topic_label}</span><span className={`font-semibold ${item.passed ? "text-teal-800" : "text-amber-700"}`}>{item.score} 分</span></div><div className="mt-1.5 h-1.5 rounded-full bg-slate-100"><div className={`h-full rounded-full ${item.passed ? "bg-teal-600" : "bg-amber-500"}`} style={{ width: `${Math.max(0, Math.min(100, item.score))}%` }}/></div></div>)}{!topics.length && <p className="py-8 text-center text-sm text-slate-400">暂无主题评分数据</p>}</div></article>
  </section>;
}
