// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it } from "vitest";

import InterviewRetryCompare from "../components/interview/InterviewRetryCompare";
import type { InterviewRetryComparison } from "../lib/interviews";

afterEach(cleanup);

const improved: InterviewRetryComparison = {
  turn_id: "turn-1",
  topic_key: "redis.persistence",
  initial_score: 52,
  retry_score: 84,
  delta: 32,
  initial_answer: "我会开启 AOF。",
  retry_answer: "我用 AOF everysec，并通过故障演练验证恢复时间和 P99 延迟。",
  diff_summary: "重答提升 32 分，回答补充了更完整的场景、行动与验证结果。",
  initial_evaluation: { improvements: ["补充线上验证数据"] },
  retry_evaluation: { strengths: ["给出了可验证的线上证据"] },
};

describe("一题二刷对比", () => {
  it("shows the score delta badge and both answer columns", () => {
    render(<InterviewRetryCompare comparison={improved} />);
    expect(screen.getByText("52 → 84 (+32)")).toBeInTheDocument();
    expect(screen.getByRole("article", { name: "初答" })).toHaveTextContent("我会开启 AOF。");
    expect(screen.getByRole("article", { name: "重答" })).toHaveTextContent("故障演练验证恢复时间");
    expect(screen.getByText(improved.diff_summary)).toBeInTheDocument();
  });

  it("marks a lower retry score without hiding either evaluation", () => {
    render(<InterviewRetryCompare comparison={{
      ...improved,
      retry_score: 44,
      delta: -8,
      retry_evaluation: { improvements: ["补充回答结构"] },
    }} />);
    expect(screen.getByText("52 → 44 (−8)")).toBeInTheDocument();
    expect(screen.getByText("补充线上验证数据")).toBeInTheDocument();
    expect(screen.getByText("补充回答结构")).toBeInTheDocument();
  });
});
