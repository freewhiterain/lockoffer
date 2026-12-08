// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { ResumeTemplateGallery } from "@/components/resume/ResumeTemplateGallery";

afterEach(cleanup);

describe("resume template gallery", () => {
  it("shows six reusable templates and filters them by role direction", () => {
    render(<ResumeTemplateGallery onUseTemplate={vi.fn()} />);
    expect(document.querySelectorAll("[data-resume-ready='true']")).toHaveLength(6);

    fireEvent.click(within(screen.getByRole("group", { name: "岗位方向筛选" })).getByRole("button", { name: "技术研发" }));
    expect(screen.getByRole("heading", { name: "Compact Tech" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Atelier Clean" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Academic Minimal" })).not.toBeInTheDocument();
  });

  it("opens a large preview and creates with the selected template", () => {
    const onUseTemplate = vi.fn();
    render(<ResumeTemplateGallery onUseTemplate={onUseTemplate} />);
    fireEvent.click(screen.getByRole("button", { name: "预览 Swiss Editorial" }));
    expect(screen.getByRole("dialog", { name: "Swiss Editorial 模板大图预览" })).toBeInTheDocument();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "用此模板创建" }));
    expect(onUseTemplate).toHaveBeenCalledWith("swiss-editorial");
  });
});
