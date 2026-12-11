// @vitest-environment jsdom
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SettingsPage from "@/app/(workspace)/settings/page";
import QuestionBankPage from "@/app/(workspace)/question-bank/page";
import LibraryPage from "@/app/(workspace)/library/page";
import ChatPage from "@/app/(workspace)/chat/page";
import ResumePaper from "@/components/resumes/ResumePaper";
import { clearAuthSession, type AuthSession } from "@/lib/auth";

const { push, replace, router } = vi.hoisted(() => { const push = vi.fn(); const replace = vi.fn(); return { push, replace, router: { push, replace, back: vi.fn(), refresh: vi.fn() } }; });
vi.mock("next/navigation", () => ({ useRouter: () => router, usePathname: () => "/dashboard", useParams: () => ({}), useSearchParams: () => new URLSearchParams() }));
vi.mock("next/link", () => ({ default: ({ href, children, ...props }: React.AnchorHTMLAttributes<HTMLAnchorElement> & { href: string }) => <a href={href} {...props}>{children}</a> }));

const session: AuthSession = { access_token: "access", refresh_token: "refresh", user: { id: "u1", email: "lin@example.com", name: "林知远" } };
const ok = (data: unknown) => new Response(JSON.stringify({ code: 0, data }), { status: 200, headers: { "Content-Type": "application/json" } });
const question = { id: "q1", domain_group: "后端", topic_key: "redis.distributed_lock", topic_label: "Redis 分布式锁", role_category: "backend", difficulty_level: 2, question_text: "如何实现分布式锁？", reference_outline: "互斥、过期时间与续期。", rubric: [], followups: [], common_pitfalls: [], company_tags: [] };
const documentItem = { id: "doc1", visibility: "private", folder: "project", title: "分布式系统笔记", file_type: "md", file_size_bytes: 1024, parse_status: "completed", chunk_count: 3, created_at: "2026-01-01", updated_at: "2026-01-01" };
const speech = { asr_provider: "browser", asr_base_url: "", asr_api_key_configured: false, asr_model: "", dashscope_api_key_configured: false, dashscope_model: "paraformer-v2", local_asr_url: "", local_asr_model: "SenseVoiceSmall", tts_provider: "browser", tts_voice: "zh-CN-XiaoxiaoNeural", tts_rate: "+0%", auto_vad: true, vad_silence_ms: 2000 };

afterEach(cleanup);

beforeEach(() => {
  clearAuthSession(); window.sessionStorage.setItem("lockoffer.auth.v1", JSON.stringify(session));
  push.mockReset(); replace.mockReset();
});

describe("SettingsPage", () => {
  it("switches tabs, manages an OpenAI-compatible model, and saves a speech preset", async () => {
    const user = userEvent.setup();
    let profiles: Array<Record<string, unknown>> = [{ id: "custom-old", name: "旧模型", base_url: "https://example.test/v1", model_fast: "old-fast", model_strong: "old-strong" }];
    let activeProfile = "default";
    let modelCreateBody: Record<string, unknown> | null = null;
    let speechPutBody: Record<string, unknown> | null = null;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input); const method = init?.method ?? "GET";
      if (url.endsWith("/settings/models") && method === "GET") return ok({ active_profile_id: activeProfile, default_profile: { id: "default", name: "系统默认模型", model_fast: "default-fast" }, profiles });
      if (url.endsWith("/settings/models") && method === "POST") { modelCreateBody = JSON.parse(String(init?.body)); profiles = [...profiles, { id: "custom-1", ...modelCreateBody }]; activeProfile = "custom-1"; return ok(profiles.at(-1)); }
      if (url.endsWith("/settings/models/active") && method === "POST") { activeProfile = JSON.parse(String(init?.body)).profile_id; return ok({}); }
      if (url.includes("/settings/models/custom-1") && method === "DELETE") { profiles = profiles.filter((profile) => profile.id !== "custom-1"); return ok({}); }
      if (url.endsWith("/settings/speech") && method === "GET") return ok(speech);
      if (url.endsWith("/settings/speech") && method === "PUT") { speechPutBody = JSON.parse(String(init?.body)); return ok({}); }
      return ok({});
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<SettingsPage />);
    expect(screen.getByRole("button", { name: "个人资料" })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "模型配置" }));
    await user.click(await screen.findByRole("button", { name: /添加自定义模型/ }));
    await user.click(screen.getByRole("button", { name: "硅基流动" }));
    await user.click(screen.getByRole("button", { name: "保存模型" }));
    await waitFor(() => expect(modelCreateBody).toMatchObject({ name: "硅基流动", base_url: "https://api.siliconflow.cn/v1", model_fast: "Qwen/Qwen2.5-7B-Instruct", model_strong: "Qwen/Qwen2.5-72B-Instruct", set_active: true }));
    expect(await screen.findByRole("heading", { name: "硅基流动" })).toBeInTheDocument();
    await user.click(within(screen.getByRole("heading", { name: "旧模型" }).closest("article")!).getByRole("button", { name: "设为当前" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/settings/models/active"), expect.objectContaining({ method: "POST" })));
    vi.stubGlobal("confirm", vi.fn(() => true));
    await user.click(screen.getByRole("button", { name: "删除硅基流动" }));
    await waitFor(() => expect(profiles.map((profile) => profile.id)).toEqual(["custom-old"]));

    await user.click(screen.getByRole("button", { name: "语音引擎" }));
    for (const provider of ["浏览器原生语音", "OpenAI 兼容 ASR", "阿里云 DashScope", "本地开源识别"]) expect(await screen.findByText(provider)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /OpenAI 兼容 ASR/ }));
    await user.click(screen.getByRole("button", { name: "硅基流动" }));
    await user.click(screen.getByRole("button", { name: "保存语音配置" }));
    await waitFor(() => expect(fetchMock).toHaveBeenCalledWith(expect.stringContaining("/settings/speech"), expect.objectContaining({ method: "PUT" })));
    expect(speechPutBody).toMatchObject({ asr_provider: "openai_compatible", asr_base_url: "https://api.siliconflow.cn/v1", asr_model: "FunAudioLLM/SenseVoiceSmall" });
  });
});

describe("QuestionBankPage", () => {
  it("loads and filters questions, selects one, and toggles the answer outline", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      return ok({ items: [question], total: 1, page: 1, page_size: 12 });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<QuestionBankPage />);
    const item = await screen.findByRole("button", { name: /如何实现分布式锁/ });
    expect(item).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "后端" }));
    await user.click(screen.getByRole("button", { name: "L2 进阶" }));
    await user.type(screen.getByRole("textbox", { name: "搜索题目" }), "分布式锁");
    await user.click(screen.getByRole("button", { name: "搜索" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([input]) => {
      const url = new URL(String(input), "http://localhost");
      return url.searchParams.get("q") === "分布式锁" && url.searchParams.get("role_category") === "backend" && url.searchParams.get("difficulty_level") === "2";
    })).toBe(true));
    await user.click(item);
    const outline = screen.getByRole("button", { name: /参考回答框架/ });
    expect(outline).toHaveAttribute("aria-expanded", "false");
    await user.click(outline);
    expect(outline).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("互斥、过期时间与续期。")).toBeInTheDocument();
  });
});

describe("LibraryPage", () => {
  it("switches scopes and previews a document as markdown in a modal", async () => {
    const user = userEvent.setup();
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = new URL(String(input), "http://localhost");
      if (url.pathname.endsWith("/preview")) return ok({ id: "doc1", title: "分布式系统笔记", content: "# 预览标题\n\n正文内容" });
      return ok({ items: url.searchParams.get("scope") === "system" ? [] : [documentItem], total: url.searchParams.get("scope") === "system" ? 0 : 1, page: 1, page_size: 12, used_bytes: 0 });
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<LibraryPage />);
    await user.click(await screen.findByRole("button", { name: "系统知识库" }));
    await waitFor(() => expect(fetchMock.mock.calls.some(([url]) => String(url).includes("scope=system"))).toBe(true));
    await user.click(screen.getByRole("button", { name: "我的资料" }));
    await user.click(await screen.findByRole("button", { name: "预览内容" }));
    expect(await screen.findByRole("dialog")).toHaveTextContent("预览标题");
    expect(screen.getByText("正文内容")).toBeInTheDocument();
  });
});

describe("ChatPage", () => {
  it("shows right-aligned nickname messages and renders an SSE response", async () => {
    const user = userEvent.setup();
    Element.prototype.scrollIntoView = vi.fn();
    const stream = new ReadableStream<Uint8Array>({ start(controller) {
      controller.enqueue(new TextEncoder().encode('event: delta\ndata: {"delta":"流式回答"}\n\nevent: done\ndata: {"content":"流式回答完成"}\n\n'));
      controller.close();
    } });
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.includes("/chat/threads/t1/messages") && init?.method === "POST") return new Response(stream, { status: 200 });
      if (url.endsWith("/chat/threads")) return ok([{ id: "t1", title: "已有对话", updated_at: "2026-01-01T00:00:00Z" }]);
      if (url.includes("/chat/threads/t1/messages")) return ok({ items: [{ id: "m1", role: "user", content: "之前的问题" }, { id: "m2", role: "assistant", content: "已有回答" }] });
      if (url.includes("/library/documents")) return ok({ items: [], total: 0, page: 1, page_size: 100 });
      if (url.includes("/applications/board")) return ok({ columns: [] });
      if (url.endsWith("/settings/models")) return ok({ profiles: [], active_profile_id: "default", default_profile: { id: "default", name: "系统默认模型", model_fast: "default-fast" } });
      return ok({});
    });
    vi.stubGlobal("fetch", fetchMock);
    render(<ChatPage />);
    expect(await screen.findByText("林知远")).toBeInTheDocument();
    const bubble = screen.getByText("之前的问题");
    expect(bubble.closest("div.ml-auto")).toBeInTheDocument();
    const input = screen.getByPlaceholderText(/描述你的问题/);
    await user.type(input, "讲讲 Redis");
    await user.click(screen.getByRole("button", { name: "发送" }));
    expect(await screen.findByText("流式回答完成")).toBeInTheDocument();
  });
});

describe("ResumePaper", () => {
  it.each(["atelier-clean", "swiss-editorial", "pine-banner", "compact-tech", "executive-split", "academic-minimal"])('%s renders ready and reports selected bullets', (templateId) => {
    const onSelectBullet = vi.fn();
    const content = { basics: { name: "林知远", headline: "后端工程师" }, projects: [{ name: "项目", bullets: ["降低接口延迟"] }] };
    const { container } = render(<ResumePaper templateId={templateId} content={content} onSelectBullet={onSelectBullet} />);
    expect(container.querySelector(`[data-resume-ready="true"][data-template="${templateId}"]`)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "降低接口延迟" }));
    expect(onSelectBullet).toHaveBeenCalledWith("projects.0.bullets.0", "降低接口延迟");
  });
});
