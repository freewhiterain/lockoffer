// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { Dialog, Loading, Notice } from "@/components/kit";

afterEach(cleanup);
it("announces loading and lets the user retry a failed action", () => {
  const retry = vi.fn();
  const view = render(<Loading />);
  expect(screen.getByRole("status")).toHaveTextContent("正在加载");
  view.rerender(<Notice retry={retry}>连接中断</Notice>);
  expect(screen.getByRole("alert")).toHaveTextContent("连接中断");
  fireEvent.click(screen.getByRole("button", { name: "重试" }));
  expect(retry).toHaveBeenCalledOnce();
});
it("allows Escape, clicking outside and the close control to dismiss a labeled dialog", () => {
  const close = vi.fn();
  render(
    <Dialog title="查看记录" onClose={close}>
      <p>记录内容</p>
    </Dialog>,
  );
  const dialog = screen.getByRole("dialog", { name: "查看记录" });
  fireEvent.click(screen.getByText("记录内容"));
  expect(close).not.toHaveBeenCalled();
  fireEvent.keyDown(dialog, { key: "Escape" });
  fireEvent.click(dialog);
  fireEvent.click(screen.getByRole("button", { name: "关闭" }));
  expect(close).toHaveBeenCalledTimes(3);
});
