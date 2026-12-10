// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SettingsPage from "../app/(workspace)/settings/page";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, routerMock } = vi.hoisted(() => ({
  apiRequestMock: vi.fn(),
  routerMock: { push: vi.fn(), replace: vi.fn() },
}));

vi.mock("next/navigation", () => ({ useRouter: () => routerMock }));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

afterEach(cleanup);

describe("模型配置中心", () => {
  let customProfiles: Array<Record<string, unknown>>;
  let activeProfileId: string | null;

  beforeEach(() => {
    sessionStorage.clear();
    apiRequestMock.mockReset();
    customProfiles = [];
    activeProfileId = "system-default";
    saveAuthSession({
      access_token: "access-token",
      refresh_token: "refresh-token",
      user: { id: "user-1", email: "lin@example.com", name: "林知远" },
    });
    apiRequestMock.mockImplementation(async (path: string, options?: RequestInit) => {
      if (path === "/auth/me") return { id: "user-1", email: "lin@example.com", name: "林知远", target_role: "backend", target_level: "campus" };
      if (path === "/settings/ai-status") return { llm_provider: "mock", llm_host: "系统配置", llm_model_fast: "mock-fast", llm_model_strong: "mock-strong", llm_api_key_configured: false, speech_provider: "local", embedding_model: "mock", embedding_dim: 3, demo_mode: true };
      if (path === "/memory/sources" || path === "/memory/issues") return [];
      if (path === "/settings/models" && options?.method === "POST") {
        const draft = JSON.parse(String(options.body));
        const item = { id: "custom-1", ...draft, api_key_configured: true };
        customProfiles.push(item);
        if (draft.set_active) activeProfileId = item.id;
        return item;
      }
      if (path === "/settings/models") return {
        active_profile_id: activeProfileId,
        default_profile: { id: "system-default", name: "系统默认模型", model_fast: "mock-fast", model_strong: "mock-strong", api_key_configured: false },
        profiles: [...customProfiles],
      };
      if (path === "/settings/models/active") {
        activeProfileId = JSON.parse(String(options?.body)).profile_id;
        return {};
      }
      if (path.startsWith("/settings/models/") && options?.method === "DELETE") {
        customProfiles = customProfiles.filter((profile) => profile.id !== path.split("/").at(-1));
        if (activeProfileId === "custom-1") activeProfileId = "system-default";
        return {};
      }
      return {};
    });
  });

  it("loads, adds from a provider preset, activates, and deletes a custom model", async () => {
    render(<SettingsPage />);
    fireEvent.click(screen.getByRole("tab", { name: "模型配置" }));
    expect(routerMock.replace).toHaveBeenCalledWith("/settings?tab=models", { scroll: false });
    expect(await screen.findByRole("heading", { name: "系统默认模型" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "添加自定义模型" }));
    fireEvent.click(screen.getByRole("button", { name: "OpenAI" }));
    expect(screen.getByRole("button", { name: "OpenAI" })).toHaveClass("is-active");
    fireEvent.change(screen.getByLabelText("API Key"), { target: { value: "sk-test-key" } });
    fireEvent.click(screen.getByRole("button", { name: "保存模型" }));

    expect(await screen.findByText("OpenAI", { selector: "h3" })).toBeInTheDocument();
    expect(apiRequestMock).toHaveBeenCalledWith("/settings/models", expect.objectContaining({
      method: "POST",
      body: expect.stringContaining('"base_url":"https://api.openai.com/v1"'),
    }));
    const card = screen.getByText("OpenAI", { selector: "h3" }).closest("article");
    expect(card).not.toBeNull();
    fireEvent.click(within(card as HTMLElement).getByRole("button", { name: "设为默认" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith("/settings/models/active", expect.objectContaining({
      method: "POST",
      body: JSON.stringify({ profile_id: "custom-1" }),
    })));
    expect(await within(card as HTMLElement).findByText("当前使用中")).toBeInTheDocument();

    fireEvent.click(within(card as HTMLElement).getByRole("button", { name: "删除" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledWith("/settings/models/custom-1", expect.objectContaining({ method: "DELETE" })));
    await waitFor(() => expect(screen.queryByText("OpenAI", { selector: "h3" })).not.toBeInTheDocument());
  });
});
