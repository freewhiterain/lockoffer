// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import React from "react";
import { afterEach, describe, expect, it, vi } from "vitest";

import AppSelect from "../components/shared/AppSelect";

afterEach(cleanup);

const options = [
  { value: "one", label: "One" },
  { value: "two", label: "Two" },
  { value: "three", label: "Three" },
];

describe("AppSelect", () => {
  it("opens on click, chooses an option, and closes", () => {
    const onChange = vi.fn();
    render(<AppSelect value="one" options={options} onChange={onChange} ariaLabel="Number" />);

    fireEvent.click(screen.getByRole("combobox", { name: "Number" }));
    fireEvent.click(screen.getByRole("option", { name: "Two" }));

    expect(onChange).toHaveBeenCalledWith("two");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("supports ArrowDown and Enter to choose the next option", () => {
    const onChange = vi.fn();
    render(<AppSelect value="one" options={options} onChange={onChange} ariaLabel="Number" />);
    const trigger = screen.getByRole("combobox", { name: "Number" });

    fireEvent.click(trigger);
    fireEvent.keyDown(trigger, { key: "ArrowDown" });
    fireEvent.keyDown(trigger, { key: "Enter" });

    expect(onChange).toHaveBeenCalledWith("two");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("closes on Escape without changing the value", () => {
    const onChange = vi.fn();
    render(<AppSelect value="one" options={options} onChange={onChange} ariaLabel="Number" />);
    const trigger = screen.getByRole("combobox", { name: "Number" });

    fireEvent.click(trigger);
    fireEvent.keyDown(trigger, { key: "Escape" });

    expect(onChange).not.toHaveBeenCalled();
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });
});
