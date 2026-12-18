// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { AuthSession } from "@/lib/auth";
import { clearAuthSession, loadAuthSession } from "@/lib/auth";
import LandingPage from "@/app/page";
import LoginPage from "@/app/login/page";
import RegisterPage from "@/app/register/page";
import AppShell from "@/components/shell/AppShell";

const { push, replace, router } = vi.hoisted(() => {
  const push = vi.fn();
  const replace = vi.fn();
  return {
    push,
    replace,
    router: { push, replace, back: vi.fn(), refresh: vi.fn() },
  };
});
vi.mock("next/navigation", () => ({
  useRouter: () => router,
  usePathname: () => "/dashboard",
  useParams: () => ({}),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock("next/link", () => ({
  default: ({
    href,
    children,
    ...props
  }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) => (
    <a href={href} {...props}>
      {children}
    </a>
  ),
}));

const session: AuthSession = {
  access_token: "access",
  refresh_token: "refresh",
  user: { id: "u1", email: "lin@example.com", name: "林知远" },
};
const response = (data: unknown, status = 200) =>
  new Response(
    JSON.stringify(
      status < 400 ? { code: 0, data } : { code: status, message: data },
    ),
    { status, headers: { "Content-Type": "application/json" } },
  );

afterEach(cleanup);

beforeEach(() => {
  clearAuthSession();
  push.mockReset();
  replace.mockReset();
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/dashboard/overview")) return response({});
      return response(session);
    }),
  );
});

describe("LandingPage", () => {
  it("keeps local examples available when demo access is disabled", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(response("演示体验暂未开放", 404)),
    );
    render(<LandingPage />);
    fireEvent.click(screen.getByRole("button", { name: /Demo/ }));
    expect(await screen.findByRole("status")).toHaveTextContent(
      "演示账号暂未开放",
    );
    expect(screen.getByRole("link", { name: "创建工作台" })).toHaveAttribute(
      "href",
      "/register",
    );
    expect(loadAuthSession()).toBeNull();
  });
  it("renders the hero and capability cards, then logs into the demo", async () => {
    const user = userEvent.setup();
    render(<LandingPage />);
    expect(screen.getByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(document.querySelectorAll("article").length).toBeGreaterThanOrEqual(
      5,
    );
    await user.click(screen.getByRole("button", { name: /Demo/ }));
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith(
        expect.stringContaining("/auth/demo-login"),
        expect.objectContaining({ method: "POST" }),
      ),
    );
    await waitFor(() => expect(loadAuthSession()).toEqual(session));
    expect(push).toHaveBeenCalledWith("/dashboard");
  });
});

describe.each([
  ["LoginPage", LoginPage, "/auth/login"],
  ["RegisterPage", RegisterPage, "/auth/register"],
] as const)("%s", (_name, Page, endpoint) => {
  it("validates required input, submits, and displays backend errors", async () => {
    const user = userEvent.setup();
    const fetchMock = vi
      .fn()
      .mockResolvedValue(response("账号信息不正确", 422));
    vi.stubGlobal("fetch", fetchMock);
    render(<Page />);
    const submit = screen.getByRole("button", {
      name: endpoint === "/auth/login" ? /登录工作台/ : /创建并进入工作台/,
    });
    fireEvent.click(submit);
    expect(fetchMock).not.toHaveBeenCalled();

    if (endpoint === "/auth/login") {
      await user.type(
        screen.getByPlaceholderText("you@example.com"),
        "lin@example.com",
      );
      await user.type(screen.getByLabelText(/密码/), "password123");
    } else {
      await user.type(screen.getByPlaceholderText(/林知远/), "林知远");
      await user.type(
        screen.getByPlaceholderText("you@example.com"),
        "lin@example.com",
      );
      await user.type(screen.getByLabelText(/密码/), "password123");
    }
    await user.click(submit);
    await waitFor(() =>
      expect(fetchMock).toHaveBeenCalledWith(
        expect.stringContaining(endpoint),
        expect.any(Object),
      ),
    );
    expect(await screen.findByText("账号信息不正确")).toBeInTheDocument();
  });
});

describe("AppShell", () => {
  it("redirects on session expiry and removes the workspace from view", async () => {
    window.sessionStorage.setItem("lockoffer.auth.v1", JSON.stringify(session));
    render(
      <AppShell>
        <div>private</div>
      </AppShell>,
    );
    expect(await screen.findByText("private")).toBeInTheDocument();
    clearAuthSession();
    fireEvent(window, new Event("lockoffer:expired"));
    expect(replace).toHaveBeenCalledWith("/login");
    expect(screen.queryByText("private")).not.toBeInTheDocument();
  });
  it("renders navigation, filters the Ctrl+K palette, and exposes all account shortcuts and logout", async () => {
    const user = userEvent.setup();
    window.sessionStorage.setItem("lockoffer.auth.v1", JSON.stringify(session));
    render(
      <AppShell>
        <div>Workspace body</div>
      </AppShell>,
    );
    expect(
      await screen.findByRole("navigation", { name: "主导航" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "总览罗盘" })).toHaveAttribute(
      "href",
      "/dashboard",
    );
    fireEvent.keyDown(document, { key: "k", ctrlKey: true });
    const search = screen.getByRole("searchbox", { name: "搜索页面与功能" });
    await user.type(search, "语音");
    expect(
      screen.getByRole("button", { name: /语音引擎设置/ }),
    ).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Offer 对比" }),
    ).not.toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });

    await user.click(
      screen.getByRole("button", { name: "打开账号与个人设置菜单" }),
    );
    expect(screen.getByRole("menu")).toHaveTextContent("林知远");
    expect(screen.getAllByRole("menuitem")).toHaveLength(6);
    for (const label of [
      "个人资料与目标",
      "AI 模型配置中心",
      "语音引擎设置",
      "记忆来源与审计",
      "问题清单追踪",
      "退出登录",
    ]) {
      expect(screen.getByRole("menuitem", { name: label })).toBeInTheDocument();
    }
    await user.click(screen.getByRole("menuitem", { name: "退出登录" }));
    await waitFor(() => expect(loadAuthSession()).toBeNull());
    expect(replace).toHaveBeenCalledWith("/login");
  });
});
