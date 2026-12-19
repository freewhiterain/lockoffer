// @vitest-environment jsdom
import type { AnchorHTMLAttributes } from "react";
import "@testing-library/jest-dom/vitest";
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import SettingsPage from "@/app/(workspace)/settings/page";
import { clearAuthSession, loadAuthSession, saveAuthSession } from "@/lib/auth";

vi.mock("next/navigation", async () => {
  const { useSyncExternalStore } = await import("react");
  return {
    useSearchParams: () =>
      new URLSearchParams(
        useSyncExternalStore(
          (notify) => {
            window.addEventListener("popstate", notify);
            return () => window.removeEventListener("popstate", notify);
          },
          () => window.location.search,
        ),
      ),
  };
});
vi.mock("next/link", () => ({
  default: ({ scroll, ...props }: AnchorHTMLAttributes<HTMLAnchorElement> & { scroll?: boolean }) => (
    <a
      {...props}
      onClick={(event) => {
        event.preventDefault();
        window.history.pushState(null, "", props.href);
        window.dispatchEvent(new PopStateEvent("popstate"));
      }}
    />
  ),
}));
const person = {
  id: "u1",
  name: "秦越",
  email: "qin@example.test",
  target_role: "前端开发",
  target_level: "campus",
};
const speech = {
  asr_provider: "browser",
  asr_base_url: "",
  asr_api_key_configured: false,
  asr_model: "",
  dashscope_api_key_configured: false,
  dashscope_model: "paraformer-v2",
  local_asr_url: "",
  local_asr_model: "SenseVoiceSmall",
  tts_provider: "browser",
  tts_voice: "zh-CN-XiaoxiaoNeural",
  tts_rate: "+0%",
  auto_vad: true,
  vad_silence_ms: 2000,
};
const preset = {
  name: "硅基流动",
  base_url: "https://api.siliconflow.cn/v1",
  model_fast: "Qwen/Qwen2.5-7B-Instruct",
  model_strong: "Qwen/Qwen2.5-72B-Instruct",
  set_active: true,
};
const custom = {
  id: "custom-old",
  name: "旧模型",
  base_url: "https://example.test/v1",
  model_fast: "old-fast",
  model_strong: "old-strong",
};
const defaults = { id: "default", name: "系统默认模型", model_fast: "default-fast" };
beforeEach(() => saveAuthSession({ access_token: "access", refresh_token: "refresh", user: person }));
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  clearAuthSession();
  window.history.replaceState(null, "", "/");
});
function ok(data: unknown) {
  return new Response(JSON.stringify({ data }), { status: 200 });
}
function api(handler: (url: string, method: string, body: Record<string, unknown>) => Response) {
  const calls: { url: string; method: string; body: Record<string, unknown> }[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
      const url = String(input).replace("/api/v1", "");
      const method = init.method ?? "GET";
      const body = init.body ? JSON.parse(String(init.body)) : {};
      calls.push({ url, method, body });
      return handler(url, method, body);
    }),
  );
  return calls;
}
function open(tab: string) {
  window.history.replaceState(null, "", "/settings?tab=" + tab);
  render(<SettingsPage />);
}
const button = (name: string) => screen.getByRole("button", { name });
const fill = (name: string, value: string) =>
  fireEvent.change(screen.getByLabelText(name), { target: { value } });

it("切换设置、套用模型预设、启用和删除配置，再保存识别预设", async () => {
  const user = userEvent.setup();
  let profiles: Array<Record<string, unknown>> = [custom];
  let activeProfile = "default";
  const calls = api((url, method, body) => {
    if (url === "/auth/me") return ok(person);
    if (url === "/settings/models" && method === "GET")
      return ok({ active_profile_id: activeProfile, default_profile: defaults, profiles });
    if (url === "/settings/models" && method === "POST") {
      profiles = [...profiles, { id: "custom-1", ...body }];
      activeProfile = "custom-1";
      return ok(profiles.at(-1));
    }
    if (url === "/settings/models/active" && method === "POST") {
      activeProfile = String(body.profile_id);
      return ok({});
    }
    if (url === "/settings/models/custom-1" && method === "DELETE") {
      profiles = profiles.filter((p) => p.id !== "custom-1");
      return ok({});
    }
    if (url === "/settings/speech") return ok(method === "GET" ? speech : { ...speech, ...body });
    throw new Error("Unexpected " + url);
  });
  open("profile");
  expect(screen.getByRole("link", { name: "个人资料" })).toHaveAttribute("aria-current", "page");
  await user.click(screen.getByRole("link", { name: "模型配置" }));
  await screen.findByRole("heading", { name: custom.name });
  await user.click(button("添加自定义模型"));
  await user.click(button("硅基流动"));
  await user.click(button("保存模型"));
  expect(await screen.findByRole("heading", { name: preset.name })).toBeInTheDocument();
  expect(calls.find((c) => c.method === "POST" && c.url === "/settings/models")?.body).toMatchObject(
    preset,
  );
  const old = screen.getByRole("heading", { name: custom.name }).closest("article")!;
  await user.click(within(old).getByRole("button", { name: "设为当前" }));
  await within(old).findByText("当前使用");
  expect(calls.find((c) => c.url === "/settings/models/active")).toMatchObject({
    method: "POST",
    body: { profile_id: "custom-old" },
  });
  await user.click(button("删除硅基流动"));
  expect(profiles).toHaveLength(2);
  await user.click(button("确认删除"));
  await waitFor(() => expect(profiles.map((p) => p.id)).toEqual(["custom-old"]));
  await user.click(screen.getByRole("link", { name: "语音引擎" }));
  for (const provider of ["浏览器原生语音", "OpenAI 兼容 ASR", "阿里云 DashScope", "本地开源识别"])
    expect(await screen.findByText(provider)).toBeInTheDocument();
  await user.click(screen.getByRole("radio", { name: /OpenAI 兼容 ASR/ }));
  await user.click(button("硅基流动"));
  await user.click(button("保存语音配置"));
  await screen.findByText("语音配置已保存");
  expect(calls.find((c) => c.url === "/settings/speech" && c.method === "PUT")?.body).toMatchObject({
    asr_provider: "openai_compatible",
    asr_base_url: "https://api.siliconflow.cn/v1",
    asr_model: "FunAudioLLM/SenseVoiceSmall",
  });
});

it("单独选择面试听写，保留原来的转写和朗读引擎", async () => {
  const user = userEvent.setup();
  const calls = api((url, _, body) => url === "/auth/me" ? ok(person) : ok({
    ...speech, qwen_available: true, qwen_dictation: false, qwen_read_aloud: false, ...body,
  }));
  open("speech");
  await user.click(await screen.findByLabelText("实时听写"));
  expect(screen.getByLabelText("流式朗读")).not.toBeChecked();
  await user.click(button("保存语音配置"));
  await screen.findByText("语音配置已保存");
  const saved = calls.find((c) => c.method === "PUT")?.body;
  expect(saved).toMatchObject({
    qwen_dictation: true, qwen_read_aloud: false, asr_provider: "browser", tts_provider: "browser",
  });
  expect(saved).not.toHaveProperty("qwen_available");
});

it("失去授权后仍能关闭已启用的实时语音", async () => {
  api((url, _, body) => url === "/auth/me" ? ok(person) : ok({
    ...speech, qwen_available: false, qwen_dictation: true, qwen_read_aloud: false, ...body,
  }));
  open("speech");
  const dictation = await screen.findByLabelText("实时听写");
  expect(screen.getByLabelText("流式朗读")).toBeDisabled();
  expect(dictation).toBeChecked();
  fireEvent.click(dictation);
  fireEvent.click(button("保存语音配置"));
  await screen.findByText("语音配置已保存");
  expect(dictation).toBeDisabled();
  expect(dictation).not.toBeChecked();
});

it("保存资料时保留登录令牌，通知工作区同步", async () => {
  const sync = vi.fn();
  window.addEventListener("lockoffer:profile", sync, { once: true });
  const calls = api((url, method, body) => ok(method === "PATCH" ? { ...person, ...body } : person));
  open("profile");
  await screen.findByLabelText("称呼");
  fill("称呼", " 晓月 ");
  fill("目标岗位", "产品设计");
  fill("求职阶段", "junior");
  fireEvent.click(button("保存资料"));
  await screen.findByText("资料已保存");
  expect(calls.at(-1)).toEqual({
    method: "PATCH",
    url: "/auth/me",
    body: { name: "晓月", target_role: "产品设计", target_level: "junior" },
  });
  expect(loadAuthSession()).toMatchObject({
    access_token: "access",
    refresh_token: "refresh",
    user: { name: "晓月" },
  });
  expect(sync).toHaveBeenCalledOnce();
});

it("自动调整难度保存为明确选项，再打开资料时仍能选回固定阶段", async () => {
  const user = userEvent.setup();
  let profile = person;
  const calls = api((_, method, body) => {
    if (method === "PATCH") profile = { ...profile, ...body };
    return ok(profile);
  });
  open("profile");
  const level = await screen.findByLabelText("求职阶段");
  expect(level).toHaveValue("campus");
  await user.selectOptions(level, "根据练习表现自动调整");
  await user.click(button("保存资料"));
  await screen.findByText("资料已保存");
  expect(calls.at(-1)).toMatchObject({ method: "PATCH", body: { target_level: "auto" } });
  expect(loadAuthSession()?.user.target_level).toBe("auto");
  cleanup();
  open("profile");
  const saved = await screen.findByLabelText("求职阶段");
  expect(saved).toHaveDisplayValue("根据练习表现自动调整");
  await user.selectOptions(saved, "senior");
  await user.click(button("保存资料"));
  await screen.findByText("资料已保存");
  expect(calls.at(-1)).toMatchObject({ method: "PATCH", body: { target_level: "senior" } });
});

it("测试已有模型并修改配置，保留未重新输入的密钥", async () => {
  const item = { ...custom, api_key_masked: "****1234", api_key_configured: true };
  const calls = api((url, method, body) => {
    if (url === "/settings/ai-ping")
      return ok({ ok: true, model: "old-fast", latency_ms: 105, reply_preview: "测试正常" });
    return ok({
      default_profile: defaults,
      active_profile_id: item.id,
      profiles: [{ ...item, ...body }],
    });
  });
  open("models");
  const article = (await screen.findByRole("heading", { name: item.name })).closest("article")!;
  fireEvent.click(within(article).getByRole("button", { name: "测试连接" }));
  await screen.findByText("测试正常");
  expect(calls.at(-1)?.body).toEqual({ profile_id: item.id });
  fireEvent.click(button("编辑旧模型"));
  expect(screen.getByLabelText("API 密钥")).toHaveValue("");
  fill("配置名称", "新模型");
  fireEvent.click(button("保存模型"));
  await screen.findByRole("heading", { name: "新模型" });
  const patch = calls.find((c) => c.method === "PATCH")!;
  expect(patch).toMatchObject({ url: "/settings/models/custom-old", body: { name: "新模型" } });
  expect(patch.body).not.toHaveProperty("api_key");
  expect(patch.body).not.toHaveProperty("set_active");
});

it("未保存的连接测试失败不会提交模型", async () => {
  const calls = api((url) =>
    url === "/settings/ai-ping"
      ? ok({ ok: false, model: "test", error: "测试服务不可达" })
      : ok({ active_profile_id: "default", default_profile: defaults, profiles: [] }),
  );
  open("models");
  await screen.findByRole("heading", { name: defaults.name });
  fireEvent.click(button("添加自定义模型"));
  fireEvent.click(button("硅基流动"));
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "测试连接" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("测试服务不可达");
  expect(calls.filter((c) => c.method === "POST")).toEqual([
    {
      url: "/settings/ai-ping",
      method: "POST",
      body: { base_url: preset.base_url, model: preset.model_fast },
    },
  ]);
});

it("语音表单只发送当前引擎，清除密钥与新密钥互斥", async () => {
  const initial = {
    ...speech,
    asr_provider: "dashscope",
    dashscope_api_key_configured: true,
    dashscope_api_key_masked: "****4321",
  };
  const calls = api((url, method, body) => ok({ ...initial, ...body }));
  open("speech");
  await screen.findByLabelText("识别服务密钥");
  fill("识别服务密钥", "not-saved");
  fireEvent.click(screen.getByLabelText("清除原密钥"));
  expect(screen.getByLabelText("识别服务密钥")).toBeDisabled();
  fill("朗读引擎", "edge_tts");
  fill("声音", "zh-CN-YunxiNeural");
  fill("语速", "+20%");
  fill("等待时长（毫秒）", "800");
  fireEvent.click(button("保存语音配置"));
  await screen.findByText("语音配置已保存");
  expect(calls.at(-1)?.body).toEqual({
    asr_provider: "dashscope",
    dashscope_model: "paraformer-v2",
    clear_dashscope_api_key: true,
    tts_provider: "edge_tts",
    tts_voice: "zh-CN-YunxiNeural",
    tts_rate: "+20%",
    auto_vad: true,
    vad_silence_ms: 800,
  });
});

it("删除来源需确认，重算状态读取失败时只重试查询", async () => {
  const source = {
    id: "m1",
    source_type: "jd_target",
    content_preview: "青山岗位技能",
    occurred_at: "2027-01-02",
    reliability: 0.8,
    version: 2,
    is_superseded: false,
  };
  let deleted = false,
    first = true;
  const calls = api((url, method) => {
    if (method === "DELETE") {
      deleted = true;
      return ok({ deleted: true, job_id: "job1" });
    }
    if (url === "/jobs/job1") {
      if (first) {
        first = false;
        return new Response(JSON.stringify({ message: "暂时无法查看进度" }), { status: 503 });
      }
      return ok({ status: "completed", progress: 100 });
    }
    return ok([
      ...(deleted ? [] : [source]),
      { ...source, id: "m0", content_preview: "旧版本", version: 1, is_superseded: true },
    ]);
  });
  open("memory");
  await screen.findByText("青山岗位技能");
  expect(screen.queryByText("旧版本")).toBeNull();
  fireEvent.click(screen.getByLabelText("显示历史版本"));
  expect(screen.getByText("旧版本")).toBeVisible();
  fireEvent.click(screen.getByLabelText("显示历史版本"));
  fireEvent.click(button("删除来源"));
  expect(deleted).toBe(false);
  fireEvent.click(button("确认删除"));
  expect(await screen.findByRole("alert")).toHaveTextContent("暂时无法查看进度");
  fireEvent.click(button("重试"));
  await screen.findByText("记忆重算完成");
  expect(calls.filter((c) => c.method === "DELETE")).toEqual([
    { url: "/memory/sources/m1", method: "DELETE", body: {} },
  ]);
  expect(calls.filter((c) => c.url === "/jobs/job1")).toHaveLength(2);
});

it("主动发起重算，显示任务失败并允许重新发起", async () => {
  const calls = api((url) =>
    url === "/memory/sources"
      ? ok([])
      : url === "/jobs/recalc"
        ? ok({ status: "failed", error_message: "请稍后再试" })
        : ok({ job_id: "recalc", progress: 0, status: "queued" }),
  );
  open("memory");
  await screen.findByLabelText("来源类型");
  fireEvent.click(button("重新计算记忆"));
  expect(await screen.findByRole("alert")).toHaveTextContent("请稍后再试");
  expect(calls.find((c) => c.method === "POST")?.url).toBe("/memory/recompute");
  expect(button("重新计算记忆")).toBeEnabled();
});

it("按状态筛选、补充纠正说明、忽略问题，保持考点练习入口", async () => {
  let issue = {
    id: "i1",
    title: "缺少边界说明",
    topic_key: "db.tx",
    status: "open",
    severity: "high",
    evidence_ids: ["e1"],
    updated_at: "2027-01-01",
  };
  const calls = api((url, method, body) => {
    if (method === "PATCH") {
      issue = { ...issue, ...body };
      return ok(issue);
    }
    return ok([issue]);
  });
  open("issues");
  await screen.findByText(issue.title);
  fill("问题状态", "open");
  await screen.findByText(issue.title);
  expect(calls.at(-1)?.url).toBe("/memory/issues?status=open");
  expect(screen.getByRole("link", { name: /练习/ })).toHaveAttribute("href", "/interviews?focus=db.tx");
  fireEvent.click(button("纠正说明"));
  fill("纠正说明", " 已解释隔离级别 ");
  fireEvent.click(button("保存说明"));
  await screen.findByText("已解释隔离级别", { selector: "p" });
  await waitFor(() => expect(button("忽略此项")).toBeEnabled());
  fireEvent.click(button("忽略此项"));
  fireEvent.click(button("确认忽略"));
  await screen.findByText("已忽略此项");
  expect(calls.filter((c) => c.method === "PATCH")).toEqual([
    { url: "/memory/issues/i1", method: "PATCH", body: { correction_note: "已解释隔离级别" } },
    { url: "/memory/issues/i1", method: "PATCH", body: { status: "dismissed" } },
  ]);
});

it("修改服务地址时不沿用原密钥，明确清除后提交空值", async () => {
  const item = { ...custom, api_key_configured: true, api_key_masked: "****1234" };
  const calls = api((url, method, body) =>
    ok({ default_profile: defaults, profiles: [{ ...item, ...body }], active_profile_id: "default" }),
  );
  open("models");
  await screen.findByRole("heading", { name: item.name });
  fireEvent.click(button("编辑旧模型"));
  fill("接口地址", "https://other.example.test/v1");
  fireEvent.click(button("保存模型"));
  expect(await screen.findByRole("alert")).toHaveTextContent("请重新输入密钥");
  expect(calls.some((c) => c.method === "PATCH")).toBe(false);
  fireEvent.click(screen.getByLabelText("清除原密钥"));
  fireEvent.click(button("保存模型"));
  await screen.findByText("模型配置已保存");
  expect(calls.at(-1)?.body).toMatchObject({ api_key: "", base_url: "https://other.example.test/v1" });
});

it("切换到本地语音识别时不会携带云端密钥或已经关闭的停顿参数", async () => {
  const calls = api((url, method, body) => ok({ ...speech, ...body }));
  open("speech");
  fireEvent.click(await screen.findByRole("radio", { name: /阿里云 DashScope/ }));
  fill("识别服务密钥", "unused");
  fireEvent.click(screen.getByRole("radio", { name: /本地开源识别/ }));
  fill("本地识别地址", "http://localhost:8080");
  fireEvent.click(screen.getByLabelText("停顿后自动结束"));
  fireEvent.click(button("保存语音配置"));
  await screen.findByText("语音配置已保存");
  expect(calls.at(-1)?.body).toEqual({
    asr_provider: "local_sensevoice",
    local_asr_url: "http://localhost:8080",
    local_asr_model: "SenseVoiceSmall",
    tts_provider: "browser",
    auto_vad: false,
  });
});
