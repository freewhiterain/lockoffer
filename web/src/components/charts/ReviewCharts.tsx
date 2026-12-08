"use client";

import React, { useEffect, useMemo, useRef, useState } from "react";
import * as echarts from "echarts";
import type { ECharts, EChartsOption } from "echarts";

import type { AudioReviewReport } from "@/lib/reviews";

const COLORS = {
  pine: "#0F3D3E",
  jade: "#0D9488",
  amber: "#D97706",
  muted: "#7C8D88",
  border: "#E4EAE7",
  grid: "#EEF2F0",
};

function useEChart(option: EChartsOption) {
  const containerRef = useRef<HTMLDivElement>(null);
  const instanceRef = useRef<ECharts | null>(null);
  const optionRef = useRef(option);
  optionRef.current = option;

  useEffect(() => {
    let resizeHandler: (() => void) | null = null;
    if (containerRef.current) {
      const chart = echarts.init(containerRef.current, undefined, { renderer: "canvas" });
      instanceRef.current = chart;
      chart.setOption(optionRef.current, { notMerge: true });
      resizeHandler = () => chart.resize();
      window.addEventListener("resize", resizeHandler);
    }
    return () => {
      if (resizeHandler) window.removeEventListener("resize", resizeHandler);
      instanceRef.current?.dispose();
      instanceRef.current = null;
    };
  }, []);

  useEffect(() => {
    instanceRef.current?.setOption(option, { notMerge: true });
  }, [option]);

  return containerRef;
}

function TargetRadarChart({ report }: { report: AudioReviewReport }) {
  const topics = report.topic_radar.length > 0
    ? report.topic_radar
    : [{ turn_index: 1, topic_key: "empty", topic_label: "暂无考点", score: 0, target_score: 65, passed: false }];
  const option = useMemo<EChartsOption>(() => ({
    animationDuration: 420,
    tooltip: { trigger: "item" },
    radar: {
      center: ["50%", "54%"],
      radius: "66%",
      indicator: topics.map(({ topic_label }) => ({ name: topic_label, max: 100 })),
      splitNumber: 4,
      axisName: { color: COLORS.muted, fontSize: 11 },
      axisLine: { lineStyle: { color: COLORS.border } },
      splitLine: { lineStyle: { color: COLORS.border, type: "dashed" } },
      splitArea: { areaStyle: { color: ["#FFFFFF", "#FBFCFB"] } },
    },
    series: [{
      type: "radar",
      data: [
        {
          name: "本场得分",
          value: topics.map(({ score }) => score),
          symbolSize: 5,
          lineStyle: { color: COLORS.pine, width: 2 },
          itemStyle: { color: COLORS.jade },
          areaStyle: { color: "rgba(13,148,136,.16)" },
        },
        {
          name: "目标线（65 分）",
          value: topics.map(({ target_score }) => target_score),
          symbol: "none",
          lineStyle: { color: COLORS.amber, width: 1.5, type: "dashed" },
          areaStyle: { opacity: 0 },
        },
      ],
    }],
  }), [topics]);
  const ref = useEChart(option);
  return <div className="review-chart-canvas" ref={ref} role="img" aria-label="考察点目标雷达" />;
}

function ScoreTrendChart({ report }: { report: AudioReviewReport }) {
  const [mode, setMode] = useState<"scores" | "trend">("scores");
  const option = useMemo<EChartsOption>(() => {
    const topicData = report.topic_radar;
    if (mode === "trend") {
      return {
        animationDuration: 300,
        tooltip: { trigger: "axis" },
        grid: { left: 40, right: 24, top: 24, bottom: 32 },
        xAxis: { type: "category", boundaryGap: report.mastery_trend.length <= 2, data: report.mastery_trend.map(({ date }) => date), axisLine: { lineStyle: { color: COLORS.border } }, axisLabel: { color: COLORS.muted, fontSize: 11 } },
        yAxis: { type: "value", min: 0, max: 100, interval: 20, axisLabel: { color: COLORS.muted, fontSize: 11 }, splitLine: { lineStyle: { color: COLORS.grid } } },
        series: [{ type: "line", name: "掌握度", data: report.mastery_trend.map(({ score }) => score), smooth: .28, symbol: "circle", symbolSize: 9, lineStyle: { color: COLORS.pine, width: 2.5 }, itemStyle: { color: COLORS.jade, borderColor: "#FFFFFF", borderWidth: 2 }, areaStyle: { color: "rgba(13,148,136,.12)" } }],
      };
    }
    return {
      animationDuration: 300,
      tooltip: { trigger: "axis", axisPointer: { type: "shadow" } },
      grid: { left: 40, right: 24, top: 28, bottom: 56 },
      xAxis: { type: "category", data: topicData.map(({ topic_label }) => topic_label), axisLine: { lineStyle: { color: COLORS.border } }, axisLabel: { color: COLORS.muted, fontSize: 11, interval: 0, rotate: topicData.length > 4 ? 18 : 0 } },
      yAxis: { type: "value", min: 0, max: 100, interval: 20, axisLabel: { color: COLORS.muted, fontSize: 11 }, splitLine: { lineStyle: { color: COLORS.grid } } },
      series: [{
        type: "bar",
        name: "逐题得分",
        data: topicData.map(({ score, passed }) => ({ value: score, itemStyle: { color: passed ? COLORS.jade : COLORS.amber, borderRadius: [6, 6, 0, 0] } })),
        barMaxWidth: 38,
        markLine: { symbol: ["none", "none"], data: [{ yAxis: 65, label: { position: "insideEndTop", formatter: "目标 65", color: COLORS.amber, fontSize: 11 } }], lineStyle: { color: COLORS.amber, type: "dashed", width: 1.5 } },
      }],
    };
  }, [mode, report]);
  const ref = useEChart(option);
  return (
    <section className="review-chart-panel">
      <header className="review-chart-header">
        <div><p className="review-eyebrow">QUESTION PERFORMANCE</p><h3>逐题得分与历史趋势</h3></div>
        <div className="review-chart-switch" role="group" aria-label="图表模式">
          <button type="button" aria-pressed={mode === "scores"} onClick={() => setMode("scores")}>得分</button>
          <button type="button" aria-pressed={mode === "trend"} onClick={() => setMode("trend")}>趋势</button>
        </div>
      </header>
      <p className="review-chart-summary" aria-live="polite">{mode === "scores" ? "逐题掌握度 · 虚线为 65 分目标" : "近期面试掌握度趋势"}</p>
      <div className="review-chart-canvas" ref={ref} role="img" aria-label="逐题得分与历史趋势" />
    </section>
  );
}

function AbilityRadarChart({ report }: { report: AudioReviewReport }) {
  const abilities = report.general_abilities;
  const bestScore = Math.max(...abilities.current);
  const lowestScore = Math.min(...abilities.current);
  const bestIndex = abilities.current.indexOf(bestScore);
  const lowestIndex = abilities.current.indexOf(lowestScore);
  const option = useMemo<EChartsOption>(() => ({
    animationDuration: 420,
    tooltip: { trigger: "item" },
    legend: { bottom: 0, icon: "circle", itemWidth: 8, itemHeight: 8, textStyle: { color: COLORS.muted, fontSize: 10 } },
    radar: {
      center: ["50%", "47%"],
      radius: "57%",
      indicator: abilities.dimensions.map((name) => ({ name, max: 100 })),
      splitNumber: 4,
      axisName: { color: COLORS.muted, fontSize: 11 },
      axisLine: { lineStyle: { color: COLORS.border } },
      splitLine: { lineStyle: { color: COLORS.border, type: "dashed" } },
      splitArea: { areaStyle: { color: ["#FFFFFF", "#FBFCFB"] } },
    },
    series: [{
      type: "radar",
      data: [
        { name: "本场表现", value: abilities.current, symbolSize: 4, lineStyle: { color: COLORS.pine, width: 2 }, itemStyle: { color: COLORS.jade }, areaStyle: { color: "rgba(13,148,136,.17)" } },
        { name: "历史平均", value: abilities.historical_avg, symbol: "none", lineStyle: { color: "#9AA9A4", type: "dashed", width: 1.5 }, itemStyle: { color: "#9AA9A4" }, areaStyle: { color: "rgba(124,141,136,.06)" } },
      ],
    }],
  }), [abilities]);
  const ref = useEChart(option);
  return (
    <section className="review-chart-panel">
      <header className="review-chart-header"><div><p className="review-eyebrow">GENERAL ABILITIES</p><h3>通用能力六维对比</h3></div><span className="review-chart-count">06 DIMENSIONS</span></header>
      <div className="review-chart-insights">
        {bestScore === lowestScore ? (
          <span>六维表现均衡 · {bestScore} 分</span>
        ) : (
          <>
            <span>最稳项 · {abilities.dimensions[bestIndex]}</span>
            <span>优先补强 · {abilities.dimensions[lowestIndex]}</span>
          </>
        )}
      </div>
      <div className="review-chart-canvas review-chart-canvas-tall" ref={ref} role="img" aria-label="通用能力六维对比" />
    </section>
  );
}

export default function ReviewCharts({ report }: { report: AudioReviewReport }) {
  return (
    <div className="review-chart-grid">
      <section className="review-chart-panel">
        <header className="review-chart-header"><div><p className="review-eyebrow">TOPIC TARGETS</p><h3>考察点与目标线</h3></div><span className="review-chart-count">TARGET 65</span></header>
        <p className="review-chart-summary">青玉绿为本场表现，琥珀虚线为掌握目标</p>
        <TargetRadarChart report={report} />
      </section>
      <ScoreTrendChart report={report} />
      <AbilityRadarChart report={report} />
    </div>
  );
}
