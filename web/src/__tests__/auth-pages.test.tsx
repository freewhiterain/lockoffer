// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import LoginPage from "../app/(auth)/login/page";
import RegisterPage from "../app/(auth)/register/page";
import { apiRequest } from "../lib/api";

const { replaceMock, apiRequestMock } = vi.hoisted(() => ({
  replaceMock: vi.fn(),
  apiRequestMock: vi.fn(),
}));

vi.mock("next/navigation", () => ({
  useRouter: () => ({ replace: replaceMock, push: vi.fn(), refresh: vi.fn() }),
}));

vi.mock("../lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("../lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

afterEach(cleanup);
beforeEach(() => {
  sessionStorage.clear();
  replaceMock.mockReset();
  apiRequestMock.mockReset();
  window.history.replaceState({}, "", "/login");
});

const session = {
  access_token: "access-token",
  refresh_token: "refresh-token",
  user: { id: "user-1", email: "lin@example.com", name: "林知远" },
};

describe("authentication pages", () => {
  it("validates login fields before calling the API", async () => {
    const user = userEvent.setup();
    render(<LoginPage />);

    await user.type(screen.getByLabelText("邮箱"), "not-an-email");
    await user.type(screen.getByLabelText("密码"), "short");
    await user.click(screen.getByRole("button", { name: "登录 LockOffer" }));

    expect(await screen.findByRole("alert")).toHaveTextContent("请填写有效的邮箱地址");
    expect(apiRequest).not.toHaveBeenCalled();
  });

  it("saves a successful login and navigates into the workspace", async () => {
    const user = userEvent.setup();
    apiRequestMock.mockResolvedValueOnce(session);
    render(<LoginPage />);

    await user.type(screen.getByLabelText("邮箱"), "lin@example.com");
    await user.type(screen.getByLabelText("密码"), "CorrectHorse123");
    await user.click(screen.getByRole("button", { name: "登录 LockOffer" }));

    await waitFor(() => expect(replaceMock).toHaveBeenCalledWith("/dashboard"));
    expect(apiRequest).toHaveBeenCalledWith(
      "/auth/login",
      expect.objectContaining({ method: "POST" }),
    );
    expect(JSON.parse(sessionStorage.getItem("lockoffer.auth.v1") ?? "null")).toEqual(session);
  });

  it("shows backend login errors and supports one-click demo login", async () => {
    const user = userEvent.setup();
    apiRequestMock.mockRejectedValueOnce(new Error("邮箱或密码错误"));
    render(<LoginPage />);
    await user.type(screen.getByLabelText("邮箱"), "lin@example.com");
    await user.type(screen.getByLabelText("密码"), "CorrectHorse123");
    await user.click(screen.getByRole("button", { name: "登录 LockOffer" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("邮箱或密码错误");

    apiRequestMock.mockResolvedValueOnce(session);
    await user.click(screen.getByRole("button", { name: "一键体验演示账号" }));
    await waitFor(() => expect(replaceMock).toHaveBeenCalledWith("/dashboard"));
    expect(apiRequest).toHaveBeenLastCalledWith("/auth/demo-login", { method: "POST" });
  });

  it("registers a user and rejects weak passwords in the browser", async () => {
    const user = userEvent.setup();
    render(<RegisterPage />);

    await user.type(screen.getByLabelText("姓名"), "林知远");
    await user.type(screen.getByLabelText("邮箱"), "lin@example.com");
    await user.type(screen.getByLabelText("目标岗位（选填）"), "后端研发");
    await user.type(screen.getByLabelText("设置密码"), "short");
    await user.click(screen.getByRole("button", { name: "创建免费账号" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("密码至少需要 8 位");
    expect(apiRequest).not.toHaveBeenCalled();

    apiRequestMock.mockResolvedValueOnce(session);
    await user.clear(screen.getByLabelText("设置密码"));
    await user.type(screen.getByLabelText("设置密码"), "CorrectHorse123");
    await user.click(screen.getByRole("button", { name: "创建免费账号" }));
    await waitFor(() => expect(replaceMock).toHaveBeenCalledWith("/dashboard"));
    expect(apiRequest).toHaveBeenCalledWith(
      "/auth/register",
      expect.objectContaining({ method: "POST" }),
    );
  });
});
