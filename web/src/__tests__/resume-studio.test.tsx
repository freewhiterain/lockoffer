// @vitest-environment jsdom
import React from "react";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import ResumePaper from "@/components/resumes/ResumePaper";
import {
  defaults,
  RESUME_TEMPLATES,
  SAMPLE_RESUME_CONTENT,
} from "@/components/resumes/templates";

afterEach(cleanup);

describe("A4 document", () => {
  it("renders imported drafts with omitted sections and plain-text bullet points", () => {
    const select = vi.fn();
    const content = {
      basics: { name: "林知远" },
      projects: [{ name: "项目", bullets: ["降低接口延迟"] }],
    };
    render(
      <ResumePaper
        content={content}
        onSelectBullet={select}
        selectedBulletPath="projects.0.bullets.0"
      />,
    );
    expect(screen.getByRole("button", { pressed: true }).textContent).toBe(
      "降低接口延迟",
    );
    fireEvent.click(screen.getByRole("button", { name: "降低接口延迟" }));
    expect(select).toHaveBeenCalledWith("projects.0.bullets.0", "降低接口延迟");
  });

  it.each(RESUME_TEMPLATES)(
    "$id shares the print contract and selectable outcomes",
    ({ id }) => {
      const select = vi.fn();
      const content = SAMPLE_RESUME_CONTENT;
      const { container, rerender } = render(
        <ResumePaper
          templateId={id}
          content={content}
          onSelectBullet={select}
          styleConfig={defaults}
        />,
      );
      const paper = container.querySelector<HTMLElement>(
        `#resume-paper[data-resume-ready=true][data-template="${id}"]`,
      );
      expect(paper).toBeTruthy();
      expect(paper?.style.getPropertyValue("--resume-margin")).toBe("14mm");
      const text = content.projects[0].bullets[0].text;
      fireEvent.click(screen.getByRole("button", { name: text }));
      expect(select).toHaveBeenCalledWith("projects.0.bullets.0", text);

      rerender(<ResumePaper templateId={id} content={content} />);
      expect(screen.queryByRole("button")).toBeNull();
      expect(screen.getByText(text)).toBeTruthy();
      expect(screen.getByText("教育背景")).toBeTruthy();
      expect(screen.getByText("实习经历")).toBeTruthy();
      expect(screen.getByText("荣誉奖项")).toBeTruthy();
      expect(screen.getByText("专业技能")).toBeTruthy();
    },
  );
});
