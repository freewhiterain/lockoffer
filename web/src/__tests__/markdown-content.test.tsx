// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { render, screen } from "@testing-library/react";
import React from "react";
import { describe, expect, it } from "vitest";

import MarkdownContent from "../components/shared/MarkdownContent";

describe("MarkdownContent", () => {
  it("renders tables, quotes, fenced code, and safe links as semantic elements", () => {
    render(<MarkdownContent content={'## Notes\n\n| Name | Value |\n| --- | --- |\n| **A** | `B` |\n\n> Keep this\n\n```ts\nconst x = 1;\n```\n\n[Docs](https://example.com)'} />);
    expect(screen.getByRole("heading", { level: 2, name: "Notes" })).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByRole("blockquote")).toHaveTextContent("Keep this");
    expect(screen.getByText("const x = 1;")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Docs" })).toHaveAttribute("rel", "noopener noreferrer");
  });

  it("does not turn unsafe links or raw HTML into executable markup", () => {
    const { container } = render(<MarkdownContent content={'[bad](javascript:alert(1))\n\n<img src=x onerror="alert(1)">'} />);
    expect(container.querySelector("a")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container).toHaveTextContent("javascript:alert(1)");
  });

  it("normalizes links split across chunk boundaries or soft line breaks", () => {
    render(
      <MarkdownContent
        content={'参考 [Go\n\n抢占实现](https://go.dev/src/runtime/preempt.go) 与 [JEP 491](https://openjdk.\norg/jeps/491) 及 [Linux `clone(2)`](https://man7.org/linux/man-pages/man2/clone.2.html)'}
      />,
    );
    expect(screen.getByRole("link", { name: "Go抢占实现" })).toHaveAttribute(
      "href",
      "https://go.dev/src/runtime/preempt.go",
    );
    expect(screen.getByRole("link", { name: "JEP 491" })).toHaveAttribute(
      "href",
      "https://openjdk.org/jeps/491",
    );
    expect(screen.getByRole("link", { name: "Linux clone(2)" })).toHaveAttribute(
      "href",
      "https://man7.org/linux/man-pages/man2/clone.2.html",
    );
  });
});
