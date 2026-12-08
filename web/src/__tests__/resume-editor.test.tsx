// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ResumeStudio } from "@/components/resume/ResumeStudio";
import { ResumeContentSchema, ResumeStyleConfigSchema } from "@/lib/resume-schema";

const content = ResumeContentSchema.parse({
  basics: { name: "周行", headline: "后端工程师", email: "zhou@example.com" },
  education: [{ id: "edu-1", school: "星海大学", degree: "本科", start_date: "2022.09", end_date: "2026.06" }],
  internships: [{ id: "intern-1", company: "松果科技", role: "后端实习生", bullets: [{ id: "bullet-1", text: "优化订单查询。" }] }],
  projects: [{ id: "project-1", name: "消息队列平台", role: "核心开发", tech_stack: ["Go", "Kafka"], bullets: [{ id: "bullet-2", text: "实现消费重试。" }] }],
  skills: [{ id: "skill-1", category: "开发语言", items: "Go、Python" }],
  awards: [],
});

const resume = {
  id: "resume-1",
  user_id: "user-1",
  title: "后端工程师简历",
  template_id: "atelier-clean" as const,
  target_job_id: null,
  content_json: content,
  style_config: ResumeStyleConfigSchema.parse({}),
  version: 1,
  is_primary: true,
};

function assistantProps() {
  return {
    onReview: vi.fn().mockResolvedValue({ summary_note: "", suggestions: [] }),
    onDecide: vi.fn().mockResolvedValue(undefined),
    onJdMatch: vi.fn().mockResolvedValue({ summary_note: "", matched: [], needs_clarification: [], real_gaps: [] }),
    onPrepareGap: vi.fn().mockResolvedValue(undefined),
    onImport: vi.fn().mockResolvedValue(resume),
  };
}

const revisions = [{
  id: "revision-1",
  version: 1,
  content_json: content,
  change_summary: "创建简历",
  created_at: "2026-12-08T09:00:00Z",
}];

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

describe("resume studio", () => {
  it("updates the preview and saves edits after the 1.5 second debounce", async () => {
    vi.useFakeTimers();
    const onSave = vi.fn().mockResolvedValue({ ...resume, version: 2 });
    render(<ResumeStudio {...assistantProps()} resume={resume} revisions={[]} onSave={onSave} onRestore={vi.fn()} onExport={vi.fn()} />);

    expect(screen.getByText("已保存 · v1")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("姓名"), { target: { value: "周行 · 后端" } });
    expect(screen.getByRole("heading", { name: "周行 · 后端" })).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(onSave).toHaveBeenCalledTimes(1);
    expect(onSave.mock.calls[0][0].content_json.basics.name).toBe("周行 · 后端");
  });

  it("switches templates and reorders sections without losing content", async () => {
    vi.useFakeTimers();
    const onSave = vi.fn().mockResolvedValue({ ...resume, version: 2 });
    render(<ResumeStudio {...assistantProps()} resume={resume} revisions={[]} onSave={onSave} onRestore={vi.fn()} onExport={vi.fn()} />);

    fireEvent.click(screen.getByRole("button", { name: "切换简历模板" }));
    fireEvent.click(screen.getByRole("option", { name: /Compact Tech/ }));
    fireEvent.click(screen.getByRole("button", { name: "将项目经历上移" }));
    expect(screen.getByText("消息队列平台")).toBeInTheDocument();

    await act(async () => { await vi.advanceTimersByTimeAsync(1500); });
    expect(onSave).toHaveBeenCalledTimes(1);
    const saved = onSave.mock.calls[0][0];
    expect(saved.template_id).toBe("compact-tech");
    expect(saved.content_json.section_order).toEqual([
      "education", "projects", "internships", "skills", "awards",
    ]);
    expect(saved.content_json.projects[0].name).toBe("消息队列平台");
    expect(saved.content_json.internships[0].company).toBe("松果科技");
  });

  it("restores a selected revision and starts PDF export", async () => {
    const onRestore = vi.fn().mockResolvedValue({ ...resume, version: 2 });
    const onExport = vi.fn().mockResolvedValue(undefined);
    render(<ResumeStudio {...assistantProps()} resume={resume} revisions={revisions} onSave={vi.fn()} onRestore={onRestore} onExport={onExport} />);

    fireEvent.click(screen.getByRole("button", { name: "版本历史" }));
    expect(screen.getByRole("dialog", { name: "简历版本历史" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "恢复 v1" }));
    await waitFor(() => expect(onRestore).toHaveBeenCalledWith("revision-1"));
    fireEvent.click(screen.getByRole("button", { name: "导出 PDF" }));
    await waitFor(() => expect(onExport).toHaveBeenCalledTimes(1));
  });

  it("refreshes the preview from the server after accepting an AI suggestion", async () => {
    const suggestedText = "将订单查询耗时降低 35%。";
    const updatedResume = {
      ...resume,
      version: 2,
      content_json: {
        ...content,
        internships: [{
          ...content.internships[0],
          bullets: [{ ...content.internships[0].bullets[0], text: suggestedText }],
        }],
      },
    };
    const initialResume = {
      ...resume,
      pending_suggestions: [{
        id: "suggestion-1",
        section_path: "/internships/0/bullets/0/text",
        suggestion_type: "rewrite",
        original_text: "优化订单查询。",
        suggested_text: suggestedText,
        reason: "保留原有事实并强化表达。",
        evidence_source: { type: "resume", quote: "优化订单查询。" },
      }],
    };
    const onDecide = vi.fn().mockResolvedValue(updatedResume);
    render(<ResumeStudio {...assistantProps()} resume={initialResume} revisions={[]} onSave={vi.fn()} onRestore={vi.fn()} onExport={vi.fn()} onDecide={onDecide} />);

    fireEvent.click(screen.getByRole("button", { name: "采纳写入" }));

    await waitFor(() => expect(onDecide).toHaveBeenCalledWith("suggestion-1", "accept", suggestedText));
    await waitFor(() => expect(document.querySelector('[data-resume-path="/internships/0/bullets/0/text"]')?.textContent).toContain(suggestedText));
    expect(screen.getByText("已保存 · v2")).toBeInTheDocument();
  });

  it("sends the selected resume bullet path to the AI rewrite action", async () => {
    const onReview = vi.fn().mockResolvedValue({ summary_note: "", suggestions: [] });
    render(<ResumeStudio {...assistantProps()} onReview={onReview} resume={resume} revisions={[]} onSave={vi.fn()} onRestore={vi.fn()} onExport={vi.fn()} />);

    fireEvent.click(document.querySelector('[data-resume-path="/internships/0/bullets/0/text"]')!);
    fireEvent.click(screen.getByRole("button", { name: "AI 精修此条" }));

    await waitFor(() => expect(onReview).toHaveBeenCalledWith({
      mode: "rewrite_bullet",
      section_path: "/internships/0/bullets/0/text",
      instruction: "",
      style: "polish",
    }));
  });
});
