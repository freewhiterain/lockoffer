// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ReviewCharts from "../components/charts/ReviewCharts";
import type { AudioReviewReport } from "../lib/reviews";

const echartsMock = vi.hoisted(() => {
  const instances: Array<{ element: HTMLElement; options: Record<string, unknown>[]; setOption: (option: Record<string, unknown>) => void; resize: () => void; dispose: () => void }> = [];
  const init = vi.fn((element: HTMLElement) => {
    const instance = {
      element,
      options: [] as Record<string, unknown>[],
      setOption(option: Record<string, unknown>) { instance.options.push(option); },
      resize: vi.fn(),
      dispose: vi.fn(),
    };
    instances.push(instance);
    return instance;
  });
  return { instances, init };
});

vi.mock("echarts", () => ({ init: echartsMock.init }));

const report: AudioReviewReport = {
  overall_score: 74,
  previous_score: 69,
  verdict: "borderline",
  verdict_label: "基础扎实，补齐表达细节后会更有说服力",
  speech_stats: { duration_min: 32, words_per_min: 148, followup_count: 4 },
  topic_radar: [
    { turn_index: 1, topic_key: "redis.persistence", topic_label: "Redis 持久化", score: 82, target_score: 65, passed: true },
    { turn_index: 2, topic_key: "mysql.index", topic_label: "MySQL 索引", score: 54, target_score: 65, passed: false },
    { turn_index: 3, topic_key: "system.design", topic_label: "系统设计", score: 71, target_score: 65, passed: true },
  ],
  general_abilities: {
    dimensions: ["知识准确", "表达结构", "项目 ownership", "问题拆解", "方案权衡", "岗位匹配"],
    current: [82, 74, 69, 78, 64, 72],
    historical_avg: [70, 68, 61, 66, 63, 70],
  },
  mastery_trend: [{ date: "12-01", score: 65 }, { date: "12-04", score: 69 }, { date: "12-08", score: 74 }],
  memory_updates: [],
  turns: [],
};

afterEach(cleanup);
beforeEach(() => {
  echartsMock.instances.length = 0;
  echartsMock.init.mockClear();
});

describe("真实面试报告图表", () => {
  it("maps topic scores against the 65-point target and keeps each topic label", async () => {
    render(<ReviewCharts report={report} />);
    await waitFor(() => expect(echartsMock.init).toHaveBeenCalledTimes(3));
    const instance = echartsMock.instances.find(({ element }) => element.getAttribute("aria-label") === "考察点目标雷达");
    expect(instance).toBeDefined();
    const option = instance?.options.at(-1) as { radar: { indicator: Array<{ name: string }> }; series: Array<{ data: Array<{ value: number[] }> }> };
    expect(option.radar.indicator.map(({ name }) => name)).toEqual(["Redis 持久化", "MySQL 索引", "系统设计"]);
    expect(option.series[0].data[0].value).toEqual([82, 54, 71]);
    expect(option.series[0].data[1].value).toEqual([65, 65, 65]);
  });

  it("switches the score chart to the chronological mastery trend", async () => {
    render(<ReviewCharts report={report} />);
    await waitFor(() => expect(echartsMock.init).toHaveBeenCalledTimes(3));
    fireEvent.click(screen.getByRole("button", { name: "趋势" }));
    expect(screen.getByText("近期面试掌握度趋势")).toBeInTheDocument();
    const instance = echartsMock.instances.find(({ element }) => element.getAttribute("aria-label") === "逐题得分与历史趋势");
    await waitFor(() => expect(instance?.options.at(-1)).toMatchObject({
      xAxis: { data: ["12-01", "12-04", "12-08"] },
      series: [{ type: "line", data: [65, 69, 74] }],
    }));
  });

  it("renders all six ability dimensions against their historical averages", async () => {
    const view = render(<ReviewCharts report={report} />);
    await waitFor(() => expect(echartsMock.init).toHaveBeenCalledTimes(3));
    const instance = echartsMock.instances.find(({ element }) => element.getAttribute("aria-label") === "通用能力六维对比");
    const option = instance?.options.at(-1) as { radar: { indicator: Array<{ name: string }> }; series: Array<{ data: Array<{ name: string; value: number[] }> }> };
    expect(option.radar.indicator.map(({ name }) => name)).toHaveLength(6);
    expect(option.series[0].data.map(({ name, value }) => [name, value])).toEqual([
      ["本场表现", [82, 74, 69, 78, 64, 72]],
      ["历史平均", [70, 68, 61, 66, 63, 70]],
    ]);
    expect(screen.getByText("最稳项 · 知识准确")).toBeInTheDocument();
    expect(screen.getByText("优先补强 · 方案权衡")).toBeInTheDocument();
    window.dispatchEvent(new Event("resize"));
    expect(echartsMock.instances.every(({ resize }) => vi.mocked(resize).mock.calls.length === 1)).toBe(true);
    view.unmount();
    expect(echartsMock.instances.every(({ dispose }) => vi.mocked(dispose).mock.calls.length === 1)).toBe(true);
  });
});
