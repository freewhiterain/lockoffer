"use client";

import { useState } from "react";
import Link from "next/link";
import type { InterviewReportPayload } from "@/lib/types";
import s from "./practice.module.css";

type ReportData = InterviewReportPayload["report"];
type TrendPoint = { date: string; score: number; session_id?: string | null };
export type Breakdown = {
  topic_radar?: ReportData["topic_radar"];
  mastery_trend?: TrendPoint[];
  general_abilities?: {
    dimensions: string[];
    current: (number | null)[];
    historical_avg: (number | null)[];
    evidence_turns?: Record<string, number[]>;
  };
};

function ScoreTrack({ score, marker }: { score: number | null; marker?: number | null }) {
  return (
    <span className={s.track} aria-hidden="true">
      {score != null && <i style={{ width: score + "%" }} />}
      {marker != null && <b style={{ left: marker + "%" }} />}
    </span>
  );
}

function Trend({ points }: { points: TrendPoint[] }) {
  if (!points.length) return <p className="muted">还没有可比较的练习。</p>;
  const x = (index: number) => (points.length < 2 ? 200 : 12 + (index / (points.length - 1)) * 376);
  const y = (score: number) => 115 - score;
  return (
    <div className="stack">
      <svg
        viewBox="0 0 400 130"
        role="img"
        aria-label={"历次得分 " + points.map((p) => p.score).join("、")}
      >
        {[0, 25, 50, 75, 100].map((score) => (
          <line
            key={score}
            x1="0"
            x2="400"
            y1={y(score)}
            y2={y(score)}
            stroke="#dce9e5"
            strokeDasharray="4 4"
          />
        ))}
        <polyline
          points={points.map(({ score }, i) => x(i) + "," + y(score)).join(" ")}
          stroke="#08776e"
          strokeWidth="2.5"
          fill="none"
        />
        {points.map(({ score, date }, i) => (
          <g key={i}>
            <circle cx={x(i)} cy={y(score)} r={4} fill="#fff" stroke="#08776e" strokeWidth={2}>
              <title>
                {date} · {score} 分
              </title>
            </circle>
            <text
              x={x(i)}
              y={y(score) + (score > 85 ? 16 : -9)}
              fontSize={11}
              fill="#0f3d3e"
              textAnchor="middle"
            >
              {score}
            </text>
          </g>
        ))}
      </svg>
      <div className="between muted">
        <span>{points[0].date}</span>
        <span>本场 · {points.at(-1)?.date}</span>
      </div>
      <details>
        <summary>查看 {points.length} 场记录</summary>
        <div className={s.rows}>
          {points.map(({ date, score, session_id }, i) => (
            <div className={s.lineItem} key={i}>
              {session_id && i < points.length - 1 ? (
                <Link className={s.link} href={"/interviews/" + session_id + "/report"}>
                  {date} · 查看报告
                </Link>
              ) : (
                date
              )}
              <strong>{score} 分</strong>
            </div>
          ))}
        </div>
      </details>
    </div>
  );
}

export default function ReportCharts({
  report,
  onSelect,
}: {
  report: Breakdown;
  onSelect: (turn: number) => void;
}) {
  const [trend, setTrend] = useState(false);
  const {
    topic_radar: topics = [],
    general_abilities: abilities,
    mastery_trend: points = [],
  } = report;
  return (
    <div className={s.pair}>
      <section className="panel stack">
        <div className="between">
          <h2>主题掌握度</h2>
          <div className="row">
            <button
              className={"button " + (trend ? "ghost" : "secondary")}
              aria-pressed={!trend}
              onClick={() => setTrend(false)}
            >
              主题得分
            </button>
            <button
              className={"button " + (trend ? "secondary" : "ghost")}
              aria-pressed={trend}
              onClick={() => setTrend(true)}
            >
              掌握趋势
            </button>
          </div>
        </div>
        {trend ? (
          <Trend points={points} />
        ) : !topics.length ? (
          <p className="muted">本场没有主题评分。</p>
        ) : (
          <>
            <small className="muted">
              金线为达标分 {topics[0].target_score}。选择考点可以回看原题。
            </small>
            <div className={s.chart}>
              {topics.map((t) => (
                <button
                  key={t.turn_index}
                  aria-label={
                    "回看第 " + t.turn_index + " 题，" + t.topic_label + " " + t.score + " 分"
                  }
                  className={s.chartLine}
                  onClick={() => onSelect(t.turn_index)}
                >
                  <span>
                    <span className={s.number}>{String(t.turn_index).padStart(2, "0")}　</span>
                    {t.topic_label}
                  </span>
                  <ScoreTrack score={t.score} marker={t.target_score} />
                  <strong className={t.passed ? s.score : s.warn}>{t.score}</strong>
                </button>
              ))}
            </div>
          </>
        )}
      </section>
      <section className="panel stack">
        <h2>综合能力画像</h2>
        <small className="muted">
          绿色表示本场分数，金线表示个人历史均值。没有足够依据的维度留空。
        </small>
        <div className={s.chart}>
          {abilities?.dimensions.map((name, i) => {
            const score = abilities.current[i],
              history = abilities.historical_avg[i];
            const evidence = abilities.evidence_turns?.[name];
            return (
              <div key={name} className={s.chartLine}>
                <span>
                  {name}
                  <small className={s.history}>{history != null ? " · " + history : ""}</small>
                </span>
                <ScoreTrack score={score} marker={history} />
                <strong className={s.score}>{score ?? "—"}</strong>
                {!!evidence?.length && (
                  <details className={s.evidence}>
                    <summary>查看依据（{evidence.length} 题）</summary>
                    <div className="row">
                      {evidence.map((index) => (
                        <button key={index} className={s.link} onClick={() => onSelect(index)}>
                          {index} 题
                        </button>
                      ))}
                    </div>
                  </details>
                )}
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
