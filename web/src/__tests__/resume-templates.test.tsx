// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it } from "vitest";

import { RESUME_TEMPLATE_IDS, RESUME_TEMPLATES } from "@/components/resume/templates";
import { ResumeContentSchema, type ResumeContent, type ResumeStyleConfig } from "@/lib/resume-schema";

const content: ResumeContent = {
  basics: {
    name: "周行",
    headline: "后端开发工程师 · 2027 届应届生",
    phone: "138-0000-0000",
    email: "zhouxing@example.com",
    city: "上海",
    links: [{ label: "GitHub", url: "https://github.com/example" }],
    avatar_url: null,
  },
  section_order: ["education", "internships", "projects", "skills", "awards"],
  education: [{
    id: "edu_1", school: "XX 大学", degree: "本科 · 计算机科学与技术",
    start_date: "2023.09", end_date: "2027.06", gpa: "3.82/4.0", highlights: ["操作系统"],
  }],
  internships: [{
    id: "int_1", company: "星河科技", role: "后端实习生", start_date: "2026.06",
    end_date: "2026.09", city: "上海", bullets: [{ id: "b_1", text: "使用 Kafka 重构订单异步链路。" }],
  }],
  projects: [{
    id: "proj_1", name: "分布式库存系统", role: "核心开发者", start_date: "2025.11",
    end_date: "2026.03", tech_stack: ["Go", "Redis"],
    bullets: [{ id: "b_2", text: "使用 Redis Lua 实现原子预扣减。" }],
  }],
  skills: [{ id: "sk_1", category: "编程语言", items: "Go、Python" }],
  awards: [{ id: "aw_1", title: "区域赛银奖", date: "2025.11", detail: "" }],
};
const style: ResumeStyleConfig = {
  font_family: "noto-sans",
  font_size_pt: 10,
  line_height: 1.42,
  page_margin_mm: 14,
  accent_color: "#0F3D3E",
  smart_one_page: true,
};

afterEach(cleanup);

describe("resume template system", () => {
  it("validates the shared schema and rejects unknown fields and duplicate sections", () => {
    expect(ResumeContentSchema.parse(content).basics.name).toBe("周行");
    expect(ResumeContentSchema.parse({}).section_order).toEqual([
      "education", "internships", "projects", "skills", "awards",
    ]);
    expect(ResumeContentSchema.safeParse({ ...content, section_order: ["education"] }).success).toBe(false);
    expect(ResumeContentSchema.safeParse({ ...content, unexpected: true }).success).toBe(false);
  });

  it("renders every built-in template from the same content without mutating it", () => {
    const before = JSON.stringify(content);
    expect(RESUME_TEMPLATE_IDS).toHaveLength(6);

    for (const id of RESUME_TEMPLATE_IDS) {
      const Template = RESUME_TEMPLATES[id].component;
      const view = render(<Template content={content} style={style} />);
      expect(screen.getByText("周行")).toBeInTheDocument();
      expect(screen.getByText("XX 大学")).toBeInTheDocument();
      expect(screen.getByText(/Redis Lua/)).toBeInTheDocument();
      view.unmount();
    }

    expect(JSON.stringify(content)).toBe(before);
  });
});
