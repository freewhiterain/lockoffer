// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import AppSelect from "@/components/ui/AppSelect";
import CircleBadge from "@/components/ui/CircleBadge";
import Drawer from "@/components/ui/Drawer";
import MarkdownContent from "@/components/ui/MarkdownContent";
import Modal from "@/components/ui/Modal";

afterEach(cleanup);

describe("AppSelect", () => {
  const options = [{ value: "a", label: "Alpha" }, { value: "b", label: "Beta" }];

  it("opens, selects an option and closes", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<AppSelect ariaLabel="Role" value="a" options={options} onChange={onChange} />);
    await user.click(screen.getByRole("combobox", { name: "Role" }));
    expect(screen.getByRole("listbox", { name: "Role" })).toBeInTheDocument();
    await user.click(screen.getByRole("option", { name: "Beta" }));
    expect(onChange).toHaveBeenCalledWith("b");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("selects by ArrowDown and Enter and closes with Escape", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    render(<AppSelect ariaLabel="Role" value="a" options={options} onChange={onChange} />);
    const trigger = screen.getByRole("combobox", { name: "Role" });
    trigger.focus();
    await user.keyboard("{ArrowDown}");
    expect(screen.getByRole("listbox")).toBeInTheDocument();
    await user.keyboard("{ArrowDown}{Enter}");
    expect(onChange).toHaveBeenCalledWith("b");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    await user.click(trigger);
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
});

describe("MarkdownContent", () => {
  it("renders common markdown blocks and safe links", () => {
    render(<MarkdownContent content={'# Heading\n\n| A | B |\n| --- | --- |\n| one | two |\n\n```ts\nconst x = 1;\n```\n\n> quote\n\n[Docs](https://example.com/path)'} />);
    expect(screen.getByRole("heading", { name: "Heading", level: 1 })).toBeInTheDocument();
    expect(screen.getByRole("table")).toBeInTheDocument();
    expect(screen.getByText("const x = 1;")).toBeInTheDocument();
    expect(screen.getByText("quote").closest("blockquote")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Docs" })).toHaveAttribute("href", "https://example.com/path");
  });

  it("normalizes links split across streamed chunks and blocks unsafe HTML and schemes", () => {
    const { container } = render(<MarkdownContent content={'[Go\n\n抢占实现](https://go.dev/src/runtime/preempt.go)\n\n[jump](javascript:alert(1))\n\n<img src=x onerror="alert(1)">'} />);
    expect(screen.getByRole("link", { name: /Go抢占实现/ })).toHaveAttribute("href", "https://go.dev/src/runtime/preempt.go");
    expect(screen.queryByRole("link", { name: "jump" })).not.toBeInTheDocument();
    expect(container.querySelector("img")).not.toBeInTheDocument();
    expect(container.textContent).toContain("<img");
  });
});

it("CircleBadge removes leading zeroes without turning zero into an empty value", () => {
  const { rerender } = render(<CircleBadge value="01" />);
  expect(screen.getByText("1")).toBeInTheDocument();
  rerender(<CircleBadge value={0} />);
  expect(screen.getByText("0")).toBeInTheDocument();
});

describe.each([["Modal", Modal], ["Drawer", Drawer]] as const)("%s", (_name, Overlay) => {
  it("renders while open and closes on Escape and backdrop click", () => {
    const onClose = vi.fn();
    const { rerender, container } = render(<Overlay open title="Panel" onClose={onClose}>Body</Overlay>);
    expect(screen.getByRole("dialog", { name: "Panel" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledTimes(1);
    fireEvent.click(container.firstElementChild!);
    expect(onClose).toHaveBeenCalledTimes(2);
    rerender(<Overlay open={false} title="Panel" onClose={onClose}>Body</Overlay>);
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });
});
