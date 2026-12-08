// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ResumeAiPanel } from "@/components/resume/ResumeAiPanel";
import type { ResumeAiSuggestion } from "@/lib/resume-ai";
import type { ResumeRecord } from "@/lib/resume-schema";

const suggestion: ResumeAiSuggestion = {
  id: "suggestion-1",
  section_path: "/projects/0/bullets/0/text",
  suggestion_type: "metric_missing",
  original_text: "负责优化接口性能。",
  suggested_text: "优化接口性能（[请核实补充：具体指标]）",
  reason: "原句没有可核实的量化结果。",
  evidence_source: { type: "resume", quote: "负责优化接口性能。" },
  status: "pending",
};

const resume = { id: "resume-1" } as ResumeRecord;

afterEach(cleanup);

describe("resume AI review panel", () => {
  it("shows a sourced diff and accepts the user's edited text", async () => {
    const onReview = vi.fn().mockResolvedValue({ summary_note: "建议补充可核实结果。", suggestions: [suggestion] });
    const onDecide = vi.fn().mockResolvedValue(undefined);
    render(<ResumeAiPanel onDecide={onDecide} onImport={vi.fn()} onJdMatch={vi.fn()} onPrepareGap={vi.fn()} onReview={onReview} />);

    fireEvent.click(screen.getByRole("button", { name: "帮我找 1 处最值得改的" }));
    expect(await screen.findByText("来源：简历原句")).toBeInTheDocument();
    const card = screen.getByLabelText("待审阅建议");
    const editor = within(card).getByRole("textbox", { name: "建议改写 /projects/0/bullets/0/text" });
    fireEvent.change(editor, { target: { value: "优化接口性能，并补充实测数据。" } });
    fireEvent.click(within(card).getByRole("button", { name: "采纳写入" }));

    await waitFor(() => expect(onDecide).toHaveBeenCalledWith("suggestion-1", "accept", "优化接口性能，并补充实测数据。"));
    expect(screen.queryByText("负责优化接口性能。")).not.toBeInTheDocument();
  });

  it("shows the JD boundary and adds a real gap to preparation", async () => {
    const gap = { jd_requirement: "具备 Kubernetes 生产集群排障经验", topic_key: "devops.k8s", advice: "简历中没有相关经历。" };
    const onPrepareGap = vi.fn().mockResolvedValue(undefined);
    const onJdMatch = vi.fn().mockResolvedValue({
      summary_note: "本分析不代表或预测真实筛选/录用概率。",
      matched: [], needs_clarification: [], real_gaps: [gap],
    });
    render(<ResumeAiPanel onDecide={vi.fn()} onImport={vi.fn()} onJdMatch={onJdMatch} onPrepareGap={onPrepareGap} onReview={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: "按 JD 定制" }));
    fireEvent.change(screen.getByLabelText("粘贴目标岗位 JD"), { target: { value: "岗位要求至少三年 Kubernetes 生产集群排障经验，能够处理线上问题。" } });
    fireEvent.click(screen.getByRole("button", { name: "开始对照" }));

    expect(await screen.findByLabelText("岗位要求对照统计")).toBeInTheDocument();
    expect(screen.getByText("本分析不代表或预测真实筛选/录用概率。")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "记入后续面试准备" }));
    await waitFor(() => expect(onPrepareGap).toHaveBeenCalledWith(gap));
  });

  it("uploads a supported resume document from the import tab", async () => {
    const onImport = vi.fn().mockResolvedValue(resume);
    render(<ResumeAiPanel onDecide={vi.fn()} onImport={onImport} onJdMatch={vi.fn()} onPrepareGap={vi.fn()} onReview={vi.fn()} />);
    fireEvent.click(screen.getByRole("tab", { name: "导入简历" }));
    const file = new File(["# 周行\n项目经历"], "resume.md", { type: "text/markdown" });
    fireEvent.change(screen.getByLabelText("选择简历文件"), { target: { files: [file] } });
    await waitFor(() => expect(onImport).toHaveBeenCalledWith(file));
  });
});
