// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { LandingExperience } from "../components/marketing/landing-experience";

const { routerReplaceMock, apiRequestMock, saveSessionMock } = vi.hoisted(() => ({
  routerReplaceMock: vi.fn(),
  apiRequestMock: vi.fn(),
  saveSessionMock: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: routerReplaceMock }),
}));

vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("../lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

vi.mock("@/lib/auth", async (importOriginal) => {
  const original = await importOriginal<typeof import("../lib/auth")>();
  return { ...original, saveAuthSession: saveSessionMock };
});

afterEach(cleanup);
beforeEach(() => {
  routerReplaceMock.mockReset();
  apiRequestMock.mockReset();
  saveSessionMock.mockReset();
});

describe("Atelier Studio landing page", () => {
  it("shows the product promise and routes visitors to demo or registration", () => {
    render(<LandingExperience />);

    expect(
      screen.getByRole("heading", {
        name: "让每一次求职准备，都累积成看得见的实力",
      }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "一键体验 Demo" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "免费开启求职工作台" })).toHaveAttribute(
      "href",
      "/register",
    );
  });

  it("signs the visitor into the demo directly from the landing header", async () => {
    const user = userEvent.setup();
    const session = {
      access_token: "demo-access",
      refresh_token: "demo-refresh",
      user: { id: "demo-user", email: "demo@lockoffer.ai", name: "林知远" },
    };
    apiRequestMock.mockResolvedValueOnce(session);
    render(<LandingExperience />);

    await user.click(screen.getByRole("button", { name: "一键体验 Demo" }));

    await waitFor(() => expect(routerReplaceMock).toHaveBeenCalledWith("/dashboard"));
    expect(apiRequestMock).toHaveBeenCalledWith("/auth/demo-login", { method: "POST" });
    expect(saveSessionMock).toHaveBeenCalledWith(session);
  });

  it("lets visitors inspect the resume diff and a controlled knowledge node", async () => {
    const user = userEvent.setup();
    render(<LandingExperience />);

    await user.click(screen.getByRole("button", { name: "优化后" }));
    expect(screen.getByText(/突出高并发写入链路/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Redis 持久化/ }));
    expect(screen.getByRole("region", { name: "能力节点证据" })).toHaveTextContent(
      "我说明了 RDB 与 AOF 的恢复取舍",
    );
  });

  it("updates evidence confidence and role-stage recommendations", async () => {
    const user = userEvent.setup();
    render(<LandingExperience />);

    const confidence = screen.getByRole("progressbar", { name: "后验置信度演示" });
    const initialValue = confidence.getAttribute("value");
    await user.click(screen.getByRole("button", { name: "模拟面试 0.8" }));
    expect(confidence.getAttribute("value")).not.toBe(initialValue);
    await user.click(screen.getByRole("button", { name: "简历自述 0.3" }));
    expect(screen.getByText(/证据门槛仍需直接面试验证/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "算法" }));
    await user.click(screen.getByRole("button", { name: "笔面试密集期" }));
    expect(screen.getByRole("list")).toHaveTextContent("训练高频算法题并口述复杂度");
  });
});
