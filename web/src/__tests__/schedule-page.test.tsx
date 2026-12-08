// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import React from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import SchedulePage from "../components/career/SchedulePage";
import { ApiError } from "../lib/api";
import { saveAuthSession } from "../lib/auth";

const { apiRequestMock, pushMock, routerMock } = vi.hoisted(() => {
  const apiRequestMock = vi.fn();
  const pushMock = vi.fn();
  return { apiRequestMock, pushMock, routerMock: { push: pushMock, replace: vi.fn() } };
});

vi.mock("next/navigation", () => ({ useRouter: () => routerMock }));
vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return { ...original, apiRequest: apiRequestMock };
});

afterEach(cleanup);
beforeEach(() => {
  window.history.replaceState({}, "", "/schedule");
  sessionStorage.clear();
  apiRequestMock.mockReset();
  pushMock.mockReset();
  saveAuthSession({
    access_token: "access-token",
    refresh_token: "refresh-token",
    user: { id: "user-1", email: "lin@example.com", name: "林知远" },
  });
});

const conflict = {
  id: "event-existing",
  title: "青松科技一面",
  start_at: "2026-12-10T14:00:00+08:00",
  end_at: "2026-12-10T15:00:00+08:00",
};

async function openAndSaveSchedule() {
  fireEvent.click(await screen.findByRole("button", { name: "新增日程" }));
  fireEvent.change(screen.getByRole("textbox", { name: "日程标题" }), { target: { value: "后端一面" } });
  fireEvent.change(screen.getByLabelText("开始时间"), { target: { value: "2026-12-10T14:30" } });
  fireEvent.change(screen.getByLabelText("结束时间"), { target: { value: "2026-12-10T15:30" } });
  fireEvent.click(screen.getByRole("button", { name: "保存日程" }));
}

describe("面试日程", () => {
  it("switches between monthly and weekly calendar views", async () => {
    apiRequestMock.mockResolvedValue([]);
    render(<SchedulePage />);
    expect(await screen.findByRole("grid", { name: "月视图日历" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "周视图" }));
    expect(screen.getByRole("grid", { name: "周视图日历" })).toBeInTheDocument();
    expect(screen.getAllByRole("gridcell")).toHaveLength(7);
  });

  it("shows the conflicting event and retries only after explicit force", async () => {
    apiRequestMock.mockImplementation(async (path: string, options?: RequestInit & { accessToken?: string }) => {
      if (path.startsWith("/schedules?")) return [];
      if (path === "/schedules" && options?.method === "POST") {
        const body = JSON.parse(String(options.body)) as { force_overlap?: boolean };
        if (!body.force_overlap) {
          throw new ApiError("面试日程时间冲突", {
            code: 40901,
            requestId: "req-conflict",
            status: 409,
            data: { conflicting_event: conflict },
          });
        }
        return { id: "event-new", title: "后端一面", event_type: "interview", start_at: conflict.start_at, end_at: conflict.end_at, status: "upcoming" };
      }
      return [];
    });
    render(<SchedulePage />);
    await openAndSaveSchedule();
    const dialog = await screen.findByRole("dialog", { name: "日程冲突" });
    expect(within(dialog).getByText(/青松科技一面/)).toBeInTheDocument();
    expect(within(dialog).getByText(/14:00.*15:00/)).toBeInTheDocument();
    fireEvent.click(within(dialog).getByRole("button", { name: "仍要强行添加" }));
    await waitFor(() => expect(apiRequestMock).toHaveBeenCalledTimes(3));
    const createCalls = apiRequestMock.mock.calls.filter((call) => call[0] === "/schedules");
    expect(JSON.parse(String(createCalls.at(-1)?.[1]?.body))).toMatchObject({ force_overlap: true });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "日程冲突" })).not.toBeInTheDocument());
  });
});

