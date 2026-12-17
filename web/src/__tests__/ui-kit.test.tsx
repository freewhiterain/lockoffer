// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import MarkdownContent from "@/components/ui/MarkdownContent";

afterEach(cleanup);
describe("MarkdownContent", () => {
  it("renders common markdown blocks and safe links", () => {
    render(
      <MarkdownContent
        content={
          "# Heading\n\n| A | B |\n| --- | --- |\n| one | two |\n\n```ts\nconst x = 1;\n```\n\n> quote\n\n[Docs](https://example.com/path)"
        }
      />,
    );
    expect(
      screen.getByRole("heading", { name: "Heading", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("const x = 1;")).toBeInTheDocument();
    expect(screen.getByText("quote").closest("blockquote")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Docs" })).toHaveAttribute(
      "href",
      "https://example.com/path",
    );
  });

  it("normalizes links split across streamed chunks and blocks unsafe HTML and schemes", () => {
    const { container } = render(
      <MarkdownContent
        content={
          '[Go\n\n抢占实现](https://go.dev/src/runtime/preempt.go)\n\n[jump](javascript:alert(1))\n\n<img src=x onerror="alert(1)">'
        }
      />,
    );
    expect(screen.getByRole("link", { name: /Go抢占实现/ })).toHaveAttribute(
      "href",
      "https://go.dev/src/runtime/preempt.go",
    );
    expect(
      screen.queryByRole("link", { name: "jump" }),
    ).not.toBeInTheDocument();
    expect(container.querySelector("img")).not.toBeInTheDocument();
    expect(container.textContent).toContain("<img");
  });
});
