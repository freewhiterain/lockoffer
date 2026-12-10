"use client";

import {
  CheckCircle2,
  Database,
  Eye,
  EyeOff,
  Pencil,
  Plus,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Volume2,
  Trash2,
  UserCog,
  X,
} from "lucide-react";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession, saveAuthSession } from "@/lib/auth";
import { fetchTtsAudioBlob } from "@/lib/voice";
import AppSelect from "@/components/shared/AppSelect";

interface UserProfile {
  id: string;
  email: string;
  name: string;
  target_role: string | null;
  target_level: string;
  preferences: Record<string, unknown>;
}

interface AiStatus {
  llm_provider: string;
  llm_host: string;
  llm_model_fast: string;
  llm_model_strong: string;
  llm_api_key_configured: boolean;
  speech_provider: string;
  embedding_model: string;
  embedding_dim: number;
  demo_mode: boolean;
}

interface AiPingResult {
  ok: boolean;
  provider: string;
  model: string;
  latency_ms: number;
  reply_preview?: string;
  error?: string;
}

interface ModelProfile {
  id: string;
  name: string;
  provider?: string;
  base_url?: string;
  model_fast: string;
  model_strong?: string | null;
  api_key_configured?: boolean;
  is_default?: boolean;
  is_system_default?: boolean;
  [key: string]: unknown;
}

interface ModelSettings {
  active_profile_id: string | null;
  default_profile: ModelProfile;
  profiles: ModelProfile[];
}

interface ModelDraft {
  name: string;
  base_url: string;
  api_key: string;
  model_fast: string;
  model_strong: string;
  set_active: boolean;
}

type AsrProvider = "browser" | "openai_compatible" | "dashscope" | "local_sensevoice";
interface SpeechSettings {
  asr_provider: AsrProvider;
  asr_base_url: string;
  asr_api_key: string;
  asr_api_key_configured: boolean;
  asr_model: string;
  dashscope_api_key: string;
  dashscope_api_key_configured: boolean;
  dashscope_model: string;
  local_asr_url: string;
  local_asr_model: string;
  tts_provider: "edge_tts" | "browser";
  tts_voice: string;
  tts_rate: string;
  auto_vad: boolean;
  vad_silence_ms: number;
}

const DEFAULT_SPEECH_SETTINGS: SpeechSettings = {
  asr_provider: "browser", asr_base_url: "", asr_api_key: "", asr_api_key_configured: false,
  asr_model: "", dashscope_api_key: "", dashscope_api_key_configured: false,
  dashscope_model: "paraformer-v2", local_asr_url: "http://host.docker.internal:8001/v1/audio/transcriptions",
  local_asr_model: "iic/SenseVoiceSmall", tts_provider: "edge_tts", tts_voice: "zh-CN-YunxiNeural",
  tts_rate: "+0%", auto_vad: true, vad_silence_ms: 2000,
};

type SettingsTab = "profile" | "models" | "speech" | "memory" | "issues";
const SETTINGS_TABS: ReadonlyArray<{ id: SettingsTab; label: string }> = [
  { id: "profile", label: "个人资料" },
  { id: "models", label: "模型配置" },
  { id: "speech", label: "语音引擎" },
  { id: "memory", label: "记忆来源" },
  { id: "issues", label: "问题清单" },
];

function readSettingsTab(search: string): SettingsTab {
  const requested = new URLSearchParams(search).get("tab");
  return SETTINGS_TABS.some((tab) => tab.id === requested) ? requested as SettingsTab : "profile";
}

const ASR_OPTIONS: Array<{ value: AsrProvider; label: string; description: string }> = [
  { value: "browser", label: "浏览器原生语音", description: "免配置、零延迟，直接调用 Chrome / Edge 语音识别" },
  { value: "openai_compatible", label: "OpenAI 兼容 ASR", description: "推荐：支持硅基流动 SenseVoice、OpenAI Whisper、Groq 等" },
  { value: "dashscope", label: "阿里云 DashScope", description: "Paraformer / FunASR 语音识别" },
  { value: "local_sensevoice", label: "本地开源 SenseVoice / FunASR", description: "连接本机或局域网服务，完全免费离线" },
];

const ASR_PRESETS = [
  { name: "硅基流动 SenseVoice", baseUrl: "https://api.siliconflow.cn/v1", model: "FunAudioLLM/SenseVoiceSmall" },
  { name: "OpenAI Whisper", baseUrl: "https://api.openai.com/v1", model: "whisper-1" },
  { name: "Groq Whisper", baseUrl: "https://api.groq.com/openai/v1", model: "whisper-large-v3-turbo" },
];

const EMPTY_MODEL_DRAFT: ModelDraft = {
  name: "", base_url: "", api_key: "", model_fast: "", model_strong: "", set_active: false,
};

const MODEL_PRESETS = [
  { name: "OpenAI", base_url: "https://api.openai.com/v1", model: "gpt-4o-mini" },
  { name: "DeepSeek", base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
  { name: "OpenRouter", base_url: "https://openrouter.ai/api/v1", model: "openai/gpt-4o-mini" },
  { name: "硅基流动", base_url: "https://api.siliconflow.cn/v1", model: "Qwen/Qwen2.5-7B-Instruct" },
  { name: "阿里云百炼", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", model: "qwen-plus" },
  { name: "本地 Ollama", base_url: "http://localhost:11434/v1", model: "qwen2.5:7b" },
];

interface MemorySourceItem {
  id: string;
  source_type: string;
  ref_id: string;
  version: number;
  reliability: number;
  occurred_at: string;
  is_superseded: boolean;
  content_preview: string;
}

interface MemoryIssueItem {
  id: string;
  issue_key: string;
  issue_type: string;
  topic_key: string;
  title: string;
  severity: string;
  status: string;
  correction_note: string | null;
}

const ISSUE_STATUS_LABELS: Record<string, string> = {
  open: "待处理",
  resolved: "已解决",
  dismissed: "已忽略",
};

const TOPIC_LABELS: Record<string, string> = {
  "redis.distributed_lock": "Redis 分布式锁",
  "redis.persistence": "Redis 持久化",
  "mysql.index": "MySQL 索引与回表",
  "mysql.mvcc": "事务隔离与 MVCC",
  "kafka.idempotency": "消息幂等与顺序消费",
  "rag.retrieval": "RAG 切片与混合召回",
  "beh.tradeoff": "方案选型与取舍权衡",
  "beh.ownership": "项目个人贡献与边界",
  "sys.high_concurrency": "高并发系统设计",
  "net.tcp": "TCP 握手挥手与拥塞控制",
  "os.epoll": "IO 多路复用与 epoll",
  "llm.transformer": "Transformer 与注意力机制",
};

const SOURCE_TYPE_LABELS: Record<string, string> = {
  real_interview: "真实面试",
  mock_interview: "模拟面试",
  resume_claim: "简历自述",
  self_check: "面后自评",
  jd_target: "目标 JD",
  library_doc: "资料库文档",
};

const ROLE_OPTIONS = [
  { value: "backend", label: "后端研发" },
  { value: "frontend", label: "前端研发" },
  { value: "algorithm", label: "AI Agent / 算法" },
  { value: "pm", label: "产品经理" },
  { value: "ops", label: "运营与增长" },
  { value: "design", label: "产品设计" },
];

const LEVEL_OPTIONS = [
  { value: "intern", label: "实习生" },
  { value: "campus", label: "校招应届" },
  { value: "junior", label: "社招初级（1-3年）" },
  { value: "senior", label: "社招高级（3年以上）" },
];

function normalizeRoleOption(value: string | null | undefined): string {
  const raw = (value ?? "").trim();
  if (!raw) return "backend";
  if (ROLE_OPTIONS.some((opt) => opt.value === raw)) return raw;
  if (/前端|frontend/i.test(raw)) return "frontend";
  if (/算法|agent|ai|大模型|algorithm/i.test(raw)) return "algorithm";
  if (/产品|pm/i.test(raw)) return "pm";
  if (/运营|增长|ops/i.test(raw)) return "ops";
  if (/设计|design|ui|ux/i.test(raw)) return "design";
  return "backend";
}

function formatTime(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "近期";
  return new Intl.DateTimeFormat("zh-CN", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export default function SettingsPage() {
  const router = useRouter();
  const [token, setToken] = useState<string | null>(null);
  const [tab, setTab] = useState<SettingsTab>("profile");
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);
  const [modelSettings, setModelSettings] = useState<ModelSettings | null>(null);
  const [modelDialogOpen, setModelDialogOpen] = useState(false);
  const [editingModel, setEditingModel] = useState<ModelProfile | null>(null);
  const [modelDraft, setModelDraft] = useState<ModelDraft>(EMPTY_MODEL_DRAFT);
  const [modelBusy, setModelBusy] = useState(false);
  const [showApiKey, setShowApiKey] = useState(false);
  const [modelFeedback, setModelFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  const [modelPingBusy, setModelPingBusy] = useState<string | null>(null);
  const [sources, setSources] = useState<MemorySourceItem[]>([]);
  const [issues, setIssues] = useState<MemoryIssueItem[]>([]);
  const [speechSettings, setSpeechSettings] = useState<SpeechSettings>(DEFAULT_SPEECH_SETTINGS);
  const [speechSaving, setSpeechSaving] = useState(false);
  const [speechFeedback, setSpeechFeedback] = useState<string | null>(null);
  const [speechFeedbackOk, setSpeechFeedbackOk] = useState(true);
  const [showSpeechKey, setShowSpeechKey] = useState(false);
  const [showDashscopeKey, setShowDashscopeKey] = useState(false);
  const [speechPreviewBusy, setSpeechPreviewBusy] = useState(false);
  const [speechPreviewPlaying, setSpeechPreviewPlaying] = useState(false);

  const [name, setName] = useState("");
  const [targetRole, setTargetRole] = useState("backend");
  const [targetLevel, setTargetLevel] = useState("campus");
  const [busy, setBusy] = useState(false);
  const [recomputeBusy, setRecomputeBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async (accessToken: string) => {
    try {
      const [me, status, sourceList, issueList, models] = await Promise.all([
        apiRequest<UserProfile>("/auth/me", { accessToken }),
        apiRequest<AiStatus>("/settings/ai-status", { accessToken }),
        apiRequest<MemorySourceItem[]>("/memory/sources", { accessToken }),
        apiRequest<MemoryIssueItem[]>("/memory/issues", { accessToken }),
        apiRequest<ModelSettings>("/settings/models", { accessToken }).catch(() => null),
      ]);
      setProfile(me);
      setName(me.name);
      setTargetRole(normalizeRoleOption(me.target_role));
      setTargetLevel(LEVEL_OPTIONS.some((opt) => opt.value === me.target_level) ? me.target_level : "campus");
      setAiStatus(status);
      if (models) setModelSettings(models);
      setSources(sourceList);
      setIssues(issueList);
      setError(null);
      const speech = await apiRequest<Partial<SpeechSettings>>("/settings/speech", { accessToken }).catch(() => null);
      if (speech) setSpeechSettings((current) => ({ ...current, ...speech }));
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "设置信息加载失败");
    }
  }, []);

  function openModelForm(model?: ModelProfile) {
    setEditingModel(model ?? null);
    setModelDraft(model ? {
      name: model.name,
      base_url: model.base_url ?? "",
      api_key: "",
      model_fast: model.model_fast,
      model_strong: model.model_strong ?? "",
      set_active: modelSettings?.active_profile_id === model.id,
    } : EMPTY_MODEL_DRAFT);
    setModelFeedback(null);
    setShowApiKey(false);
    setModelDialogOpen(true);
  }

  async function refreshModels(accessToken = token) {
    if (!accessToken) return;
    const models = await apiRequest<ModelSettings>("/settings/models", { accessToken });
    setModelSettings(models);
  }

  async function saveModel(event: React.FormEvent) {
    event.preventDefault();
    if (!token || modelBusy) return;
    setModelBusy(true);
    setModelFeedback(null);
    try {
      const body = {
        name: modelDraft.name.trim(),
        base_url: modelDraft.base_url.trim(),
        api_key: modelDraft.api_key,
        model_fast: modelDraft.model_fast.trim(),
        model_strong: modelDraft.model_strong.trim() || null,
        set_active: modelDraft.set_active,
      };
      if (editingModel) {
        await apiRequest(`/settings/models/${encodeURIComponent(editingModel.id)}`, {
          method: "PATCH", accessToken: token, body: JSON.stringify(body),
        });
      } else {
        await apiRequest("/settings/models", { method: "POST", accessToken: token, body: JSON.stringify(body) });
      }
      await refreshModels(token);
      setModelDialogOpen(false);
      setNotice(editingModel ? "模型配置已更新。" : "自定义模型已添加。 ");
    } catch (cause) {
      setModelFeedback({ ok: false, text: cause instanceof Error ? cause.message : "保存模型失败，请检查配置后重试。" });
    } finally {
      setModelBusy(false);
    }
  }

  async function activateModel(profileId: string) {
    if (!token) return;
    try {
      await apiRequest("/settings/models/active", { method: "POST", accessToken: token, body: JSON.stringify({ profile_id: profileId }) });
      await refreshModels(token);
      setNotice("当前使用模型已切换。 ");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "切换模型失败。");
    }
  }

  async function removeModel(model: ModelProfile) {
    if (!token) return;
    try {
      await apiRequest(`/settings/models/${encodeURIComponent(model.id)}`, { method: "DELETE", accessToken: token });
      await refreshModels(token);
      setNotice("模型配置已删除。 ");
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "删除模型失败。");
    }
  }

  async function testModel(profile?: ModelProfile) {
    if (!token) return;
    const key = profile?.id ?? "draft";
    setModelPingBusy(key);
    setModelFeedback(null);
    try {
      const body = profile ? { profile_id: profile.id } : {
        base_url: modelDraft.base_url.trim(), api_key: modelDraft.api_key,
        model: modelDraft.model_fast.trim(),
      };
      const result = await apiRequest<AiPingResult>("/settings/ai-ping", {
        method: "POST", accessToken: token, body: JSON.stringify(body),
      });
      setModelFeedback({ ok: result.ok, text: result.ok ? `连通成功 · ${result.model} · ${result.latency_ms}ms` : `连通失败：${result.error ?? "请检查配置"}` });
    } catch (cause) {
      setModelFeedback({ ok: false, text: cause instanceof Error ? cause.message : "连通性测试失败。" });
    } finally {
      setModelPingBusy(null);
    }
  }

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      return;
    }
    setToken(session.access_token);
    void loadAll(session.access_token);
  }, [loadAll, router]);

  useEffect(() => {
    const syncTab = () => setTab(readSettingsTab(window.location.search));
    syncTab();
    window.addEventListener("popstate", syncTab);
    return () => window.removeEventListener("popstate", syncTab);
  }, []);

  function changeTab(nextTab: SettingsTab) {
    setTab(nextTab);
    router.replace(`/settings?tab=${nextTab}`, { scroll: false });
  }

  async function saveProfile(event: React.FormEvent) {
    event.preventDefault();
    if (!token || busy) return;
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await apiRequest<UserProfile>("/auth/me", {
        method: "PATCH",
        accessToken: token,
        body: JSON.stringify({
          name: name.trim(),
          target_role: targetRole,
          target_level: targetLevel,
        }),
      });
      setProfile(updated);
      const currentSession = loadAuthSession();
      if (currentSession) {
        saveAuthSession({
          ...currentSession,
          user: {
            ...currentSession.user,
            name: updated.name,
            target_role: updated.target_role,
            target_level: updated.target_level,
          },
        });
      }
      setNotice("个人目标与偏好已保存。");
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "保存失败，请重试");
    } finally {
      setBusy(false);
    }
  }

  async function deleteSource(sourceId: string) {
    if (!token) return;
    setError(null);
    setNotice(null);
    try {
      await apiRequest(`/memory/sources/${sourceId}`, {
        method: "DELETE",
        accessToken: token,
      });
      setNotice("已删除该条记忆来源，系统正在从剩余来源重新计算你的能力状态。");
      await loadAll(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "删除来源失败");
    }
  }

  async function triggerRecompute() {
    if (!token || recomputeBusy) return;
    setRecomputeBusy(true);
    setNotice(null);
    setError(null);
    try {
      await apiRequest("/memory/recompute", {
        method: "POST",
        accessToken: token,
      });
      setNotice("已触发长期记忆全量重算，稍后刷新罗盘即可查看最新状态。");
      await loadAll(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "触发重算失败");
    } finally {
      setRecomputeBusy(false);
    }
  }

  async function dismissIssue(issueId: string, nextStatus: "dismissed" | "open") {
    if (!token) return;
    try {
      await apiRequest(`/memory/issues/${issueId}`, {
        method: "PATCH",
        accessToken: token,
        body: JSON.stringify({ status: nextStatus }),
      });
      await loadAll(token);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "更新问题状态失败");
    }
  }

  function applyAsrPreset(preset: typeof ASR_PRESETS[number]) {
    setSpeechSettings((current) => ({ ...current, asr_provider: "openai_compatible", asr_base_url: preset.baseUrl, asr_model: preset.model }));
  }

  async function saveSpeechSettings() {
    if (!token || speechSaving) return;
    setSpeechSaving(true);
    setSpeechFeedback(null);
    setSpeechFeedbackOk(true);
    try {
      const speechConfig = {
        asr_provider: speechSettings.asr_provider,
        asr_base_url: speechSettings.asr_base_url,
        asr_api_key: speechSettings.asr_api_key,
        asr_model: speechSettings.asr_model,
        dashscope_api_key: speechSettings.dashscope_api_key,
        dashscope_model: speechSettings.dashscope_model,
        local_asr_url: speechSettings.local_asr_url,
        local_asr_model: speechSettings.local_asr_model,
        tts_provider: speechSettings.tts_provider,
        tts_voice: speechSettings.tts_voice,
        tts_rate: speechSettings.tts_rate,
        auto_vad: speechSettings.auto_vad,
        vad_silence_ms: speechSettings.vad_silence_ms,
      };
      const saved = await apiRequest<Partial<SpeechSettings>>("/settings/speech", {
        method: "PUT", accessToken: token, body: JSON.stringify(speechConfig),
      });
      setSpeechSettings((current) => ({ ...current, ...saved, asr_api_key: "", dashscope_api_key: "" }));
      if (speechSettings.asr_api_key) setSpeechSettings((current) => ({ ...current, asr_api_key_configured: true }));
      if (speechSettings.dashscope_api_key) setSpeechSettings((current) => ({ ...current, dashscope_api_key_configured: true }));
      setSpeechFeedback("语音配置已保存");
    } catch (cause) {
      setSpeechFeedbackOk(false);
      setSpeechFeedback(cause instanceof Error ? cause.message : "保存失败，请稍后重试");
    } finally {
      setSpeechSaving(false);
    }
  }

  async function previewSpeech() {
    setSpeechPreviewBusy(true);
    try {
      const blob = await fetchTtsAudioBlob("你好，我们开始今天的模拟面试。请结合一个真实项目，说明你做出的关键判断和验证结果。", token ?? "", {
        voice: speechSettings.tts_voice, rate: speechSettings.tts_rate,
      });
      const url = URL.createObjectURL(blob);
      const audio = new Audio(url);
      audio.onended = () => { URL.revokeObjectURL(url); setSpeechPreviewPlaying(false); };
      await audio.play();
      setSpeechPreviewPlaying(true);
    } catch {
      if (window.speechSynthesis && typeof SpeechSynthesisUtterance !== "undefined") {
        window.speechSynthesis.cancel();
        const utterance = new SpeechSynthesisUtterance("你好，我们开始今天的模拟面试。请结合一个真实项目，说明你做出的关键判断和验证结果。");
        utterance.lang = "zh-CN";
        utterance.onend = () => setSpeechPreviewPlaying(false);
        setSpeechPreviewPlaying(true);
        window.speechSynthesis.speak(utterance);
      }
    } finally {
      setSpeechPreviewBusy(false);
    }
  }

  return (
    <div className="studio-page">
      <div className="workspace-compact-bar is-start">
        <div className="studio-tabs" role="tablist" aria-label="设置分组">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "profile"}
            onClick={() => changeTab("profile")}
          >
            <UserCog size={15} /> 个人资料
          </button>
          <button type="button" role="tab" aria-selected={tab === "models"} onClick={() => changeTab("models")}>
            <Sparkles size={15} /> 模型配置
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "memory"}
            onClick={() => changeTab("memory")}
          >
            <Database size={15} /> 记忆来源 ({sources.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "issues"}
            onClick={() => changeTab("issues")}
          >
            <ShieldCheck size={15} /> 问题清单 ({issues.length})
          </button>
          <button type="button" role="tab" aria-selected={tab === "speech"} onClick={() => changeTab("speech")}>
            <Volume2 size={15} /> 语音引擎
          </button>
        </div>
      </div>

      {error && (
        <div className="studio-alert is-danger" role="alert">
          {error}
        </div>
      )}
      {notice && (
        <div className="studio-alert is-success" role="status">
          <CheckCircle2 size={16} />
          <span>{notice}</span>
        </div>
      )}

      {(tab === "profile" || tab === "models") && (
        <div className="settings-two-col">
          <section className="studio-card" hidden={tab !== "profile"}>
            <div className="studio-card-head">
              <div>
                <h2>求职画像与目标</h2>
              </div>
            </div>
            <form className="studio-form" onSubmit={(e) => void saveProfile(e)}>
              <label className="studio-field">
                <span>账号邮箱</span>
                <input type="text" value={profile?.email ?? ""} disabled />
              </label>
              <label className="studio-field">
                <span>昵称</span>
                <input
                  type="text"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  required
                />
              </label>
              <div className="studio-field-row">
                <label className="studio-field">
                  <span>主攻岗位方向</span>
                  <AppSelect ariaLabel="主攻岗位方向" value={targetRole} onChange={setTargetRole} options={ROLE_OPTIONS} />
                </label>
                <label className="studio-field">
                  <span>目标职级</span>
                  <AppSelect ariaLabel="目标职级" value={targetLevel} onChange={setTargetLevel} options={LEVEL_OPTIONS} />
                </label>
              </div>
              <button className="button button-primary" type="submit" disabled={busy}>
                {busy ? "保存中…" : "保存目标设置"}
              </button>
            </form>
          </section>

          <section className="studio-card settings-model-center" hidden={tab !== "models"}>
            <div className="studio-card-head settings-model-heading"><div><h2>模型配置中心</h2><p className="studio-card-desc">管理默认引擎与兼容 OpenAI 接口的自定义模型。</p></div><button className="button button-primary" type="button" onClick={() => openModelForm()}><Plus size={15} />添加自定义模型</button></div>
            {modelSettings && <div className="settings-active-summary"><span className="studio-badge is-brand">当前使用</span><strong>{modelSettings.profiles.find((item) => item.id === modelSettings.active_profile_id)?.name ?? modelSettings.default_profile.name ?? "系统默认模型"}</strong><span className="mono">{modelSettings.profiles.find((item) => item.id === modelSettings.active_profile_id)?.model_fast ?? modelSettings.default_profile.model_fast}</span></div>}
            <div className="settings-model-list">
              {modelSettings && [modelSettings.default_profile, ...modelSettings.profiles.filter((item) => item.id !== modelSettings.default_profile.id)].map((item, index) => {
                const system = index === 0;
                const active = modelSettings.active_profile_id === item.id || (!modelSettings.active_profile_id && system);
                return <article className={`settings-model-card${active ? " is-active" : ""}`} key={item.id}>
                  <div className="settings-model-card-top"><div><h3>{system ? "系统默认模型" : item.name}</h3><span>{system ? (aiStatus?.llm_host || item.provider || "系统配置") : item.base_url}</span></div>{active ? <span className="studio-badge is-mastered">当前使用中</span> : <button className="button button-quiet" type="button" onClick={() => void activateModel(item.id)}>设为默认</button>}</div>
                  <dl><div><dt>快速模型</dt><dd className="mono">{item.model_fast || "—"}</dd></div><div><dt>深度模型</dt><dd className="mono">{item.model_strong || "未设置"}</dd></div><div><dt>API Key</dt><dd>{item.api_key_configured ? "已配置 · 已脱敏" : system ? (aiStatus?.llm_api_key_configured ? "已配置 · 已脱敏" : "未配置") : "未配置"}</dd></div></dl>
                  <div className="settings-model-actions"><button className="button button-secondary" type="button" disabled={modelPingBusy === item.id} onClick={() => void testModel(item)}>{modelPingBusy === item.id ? "测试中…" : "测试连通"}</button>{!system && <><button className="button button-quiet" type="button" onClick={() => openModelForm(item)}><Pencil size={14} />编辑</button><button className="button button-quiet is-danger" type="button" onClick={() => void removeModel(item)}><Trash2 size={14} />删除</button></>}</div>
                </article>;
              })}
              {!modelSettings && <div className="studio-empty">正在加载模型配置，稍后即可管理自定义模型。</div>}
            </div>
          </section>
        </div>
      )}

      {tab === "memory" && (
        <section className="studio-card">
          <div className="studio-card-head">
            <div>
              <h2>每条记忆皆可溯源与删除</h2>
              <p className="studio-card-desc">
                删掉任意来源片段后，系统将自动从剩余真实来源重算你的能力图谱与问题清单，不留“幽灵结论”。
              </p>
            </div>
            <button
              className="button button-quiet"
              type="button"
              disabled={recomputeBusy}
              onClick={() => void triggerRecompute()}
            >
              <RefreshCw size={15} />
              {recomputeBusy ? "重算中…" : "全量重算记忆"}
            </button>
          </div>

          <div className="memory-source-list">
            {sources.map((src) => (
              <article
                className={src.is_superseded ? "memory-source-row is-superseded" : "memory-source-row"}
                key={src.id}
              >
                <div className="memory-source-main">
                  <div className="memory-source-meta">
                    <span className="studio-badge is-brand">
                      {SOURCE_TYPE_LABELS[src.source_type] ?? src.source_type}
                    </span>
                    <span className="mono">可靠度 {Math.round(src.reliability * 100)}%</span>
                    <span className="mono">v{src.version}</span>
                    <span>{formatTime(src.occurred_at)}</span>
                    {src.is_superseded && <span className="studio-badge is-neutral">已被新版本取代</span>}
                  </div>
                  <p>{src.content_preview}</p>
                </div>
                <button
                  className="studio-icon-danger"
                  type="button"
                  aria-label="删除此记忆来源"
                  onClick={() => void deleteSource(src.id)}
                >
                  <Trash2 size={15} /> 删除
                </button>
              </article>
            ))}
            {sources.length === 0 && <p className="studio-empty">当前还没有写入记忆来源。</p>}
          </div>
        </section>
      )}

      {tab === "issues" && (
        <section className="studio-card">
          <div className="studio-card-head">
            <div>
              
              <h2>长期记忆问题追踪</h2>
            </div>
          </div>
          <div className="memory-source-list">
            {issues.map((issue) => (
              <article className="memory-source-row" key={issue.id}>
                <div className="memory-source-main">
                  <div className="memory-source-meta">
                    <span
                      className={
                        issue.status === "resolved"
                          ? "studio-badge is-mastered"
                          : issue.severity === "high"
                            ? "studio-badge is-danger"
                            : "studio-badge is-warning"
                      }
                    >
                      <Sparkles size={12} /> {ISSUE_STATUS_LABELS[issue.status] ?? issue.status}
                    </span>
                    <span>{TOPIC_LABELS[issue.topic_key] ?? issue.topic_key}</span>
                  </div>
                  <strong>{issue.title}</strong>
                </div>
                {issue.status !== "dismissed" ? (
                  <button
                    className="button button-quiet"
                    type="button"
                    onClick={() => void dismissIssue(issue.id, "dismissed")}
                  >
                    暂不提醒
                  </button>
                ) : (
                  <button
                    className="button button-quiet"
                    type="button"
                    onClick={() => void dismissIssue(issue.id, "open")}
                  >
                    恢复追踪
                  </button>
                )}
              </article>
            ))}
            {issues.length === 0 && <p className="studio-empty">目前没有待处理问题，继续保持！</p>}
          </div>
        </section>
      )}
      {tab === "speech" && (
        <div className="settings-two-col settings-speech-layout">
          <section className="studio-card settings-speech-card">
            <div className="studio-card-head"><div><h2>语音转文字（ASR）引擎配置</h2><p className="studio-card-desc">选择回答录音使用的识别服务。</p></div></div>
            <div className="settings-asr-options" role="radiogroup" aria-label="语音转文字引擎">
              {ASR_OPTIONS.map((option) => (
                <button className={`settings-asr-option${speechSettings.asr_provider === option.value ? " is-selected" : ""}`} type="button" role="radio" aria-checked={speechSettings.asr_provider === option.value} key={option.value} onClick={() => setSpeechSettings((current) => ({ ...current, asr_provider: option.value }))}>
                  <span className="settings-asr-radio" />
                  <span><strong>{option.label}</strong><small>{option.description}</small></span>
                </button>
              ))}
            </div>

            {speechSettings.asr_provider === "browser" && <p className="settings-speech-note">无需 API Key，Chrome / Edge 会直接使用浏览器内置语音识别。</p>}
            {speechSettings.asr_provider === "openai_compatible" && <div className="settings-speech-fields">
              <div className="settings-provider-presets">{ASR_PRESETS.map((preset) => <button className={speechSettings.asr_base_url.replace(/\/$/, "") === preset.baseUrl.replace(/\/$/, "") ? "is-active" : ""} key={preset.name} type="button" onClick={() => applyAsrPreset(preset)}>{preset.name}</button>)}</div>
              <label className="studio-field"><span>API Base URL</span><input aria-label="API Base URL" type="url" placeholder="https://api.openai.com/v1" value={speechSettings.asr_base_url} onChange={(event) => setSpeechSettings((current) => ({ ...current, asr_base_url: event.target.value }))} /></label>
              <label className="studio-field"><span>API Key</span><span className="settings-model-key"><input aria-label="API Key" autoComplete="new-password" type={showSpeechKey ? "text" : "password"} placeholder={speechSettings.asr_api_key_configured ? "已配置 sk-****xxxx，留空保持不变" : "输入 ASR API Key"} value={speechSettings.asr_api_key} onChange={(event) => setSpeechSettings((current) => ({ ...current, asr_api_key: event.target.value }))} /><button aria-label={showSpeechKey ? "隐藏 ASR API Key" : "显示 ASR API Key"} onClick={() => setShowSpeechKey((shown) => !shown)} type="button">{showSpeechKey ? <EyeOff size={15} /> : <Eye size={15} />}</button></span></label>
              <label className="studio-field"><span>模型名称</span><input aria-label="模型名称" placeholder="FunAudioLLM/SenseVoiceSmall" value={speechSettings.asr_model} onChange={(event) => setSpeechSettings((current) => ({ ...current, asr_model: event.target.value }))} /></label>
            </div>}
            {speechSettings.asr_provider === "dashscope" && <div className="settings-speech-fields">
              <label className="studio-field"><span>DashScope API Key</span><span className="settings-model-key"><input aria-label="DashScope API Key" autoComplete="new-password" type={showDashscopeKey ? "text" : "password"} placeholder={speechSettings.dashscope_api_key_configured ? "已配置 sk-****xxxx，留空保持不变" : "输入 DashScope API Key"} value={speechSettings.dashscope_api_key} onChange={(event) => setSpeechSettings((current) => ({ ...current, dashscope_api_key: event.target.value }))} /><button aria-label={showDashscopeKey ? "隐藏 DashScope API Key" : "显示 DashScope API Key"} onClick={() => setShowDashscopeKey((shown) => !shown)} type="button">{showDashscopeKey ? <EyeOff size={15} /> : <Eye size={15} />}</button></span></label>
              <label className="studio-field"><span>识别模型</span><AppSelect ariaLabel="识别模型" value={speechSettings.dashscope_model} onChange={(value) => setSpeechSettings((current) => ({ ...current, dashscope_model: value }))} size="lg" options={[{ value: "paraformer-v2", label: "paraformer-v2" }, { value: "paraformer-realtime-v2", label: "paraformer-realtime-v2" }]} /></label>
            </div>}
            {speechSettings.asr_provider === "local_sensevoice" && <div className="settings-speech-fields">
              <label className="studio-field"><span>本地接口地址</span><input aria-label="本地接口地址" type="url" value={speechSettings.local_asr_url} onChange={(event) => setSpeechSettings((current) => ({ ...current, local_asr_url: event.target.value }))} /></label>
              <label className="studio-field"><span>模型名称</span><input aria-label="模型名称" value={speechSettings.local_asr_model} onChange={(event) => setSpeechSettings((current) => ({ ...current, local_asr_model: event.target.value }))} /></label>
              <p className="settings-speech-note">支持 OpenAI `/v1/audio/transcriptions` 与 FunASR `/api/v1/asr` 接口。</p>
            </div>}
          </section>

          <section className="studio-card settings-speech-card">
            <div className="studio-card-head"><div><h2>面试官语音（TTS）与停顿检测</h2><p className="studio-card-desc">设置题目播报音色与候选人停顿判定方式。</p></div></div>
            <div className="settings-speech-fields">
              <fieldset className="settings-speech-choice"><legend>播报方式</legend><label><input type="radio" name="tts-provider" value="edge_tts" checked={speechSettings.tts_provider === "edge_tts"} onChange={() => setSpeechSettings((current) => ({ ...current, tts_provider: "edge_tts" }))} />Edge-TTS 拟真神经语音（免费推荐）</label><label><input type="radio" name="tts-provider" value="browser" checked={speechSettings.tts_provider === "browser"} onChange={() => setSpeechSettings((current) => ({ ...current, tts_provider: "browser" }))} />浏览器默认朗读</label></fieldset>
              <label className="studio-field"><span>面试官音色</span><AppSelect ariaLabel="面试官音色" value={speechSettings.tts_voice} onChange={(value) => setSpeechSettings((current) => ({ ...current, tts_voice: value }))} size="lg" options={[{ value: "zh-CN-YunxiNeural", label: "云希 · 沉稳男声（技术面试官推荐）" }, { value: "zh-CN-XiaoxiaoNeural", label: "晓晓 · 亲和女声（自然流畅）" }, { value: "zh-CN-YunjianNeural", label: "云健 · 资深架构师男声" }, { value: "zh-CN-XiaoyiNeural", label: "晓伊 · 清晰干练女声" }]} /></label>
              <label className="studio-field"><span>播报语速</span><AppSelect ariaLabel="播报语速" value={speechSettings.tts_rate} onChange={(value) => setSpeechSettings((current) => ({ ...current, tts_rate: value }))} size="lg" options={[{ value: "-10%", label: "-10% 稍慢" }, { value: "+0%", label: "+0% 标准" }, { value: "+10%", label: "+10% 稍快" }, { value: "+15%", label: "+15% 紧凑" }]} /></label>
              <button className="button button-secondary settings-speech-preview" disabled={speechPreviewBusy || speechPreviewPlaying} onClick={() => void previewSpeech()} type="button"><Volume2 size={15} />{speechPreviewBusy ? "正在试听…" : speechPreviewPlaying ? "正在播放…" : "试听当前音色"}</button>
              <label className="settings-speech-vad"><input type="checkbox" checked={speechSettings.auto_vad} onChange={(event) => setSpeechSettings((current) => ({ ...current, auto_vad: event.target.checked }))} /><span><strong>自动停顿检测（无需部署模型）</strong><small>纯浏览器音量能量检测，无需部署任何模型；录音时也随时可手动点击结束。</small></span></label>
              <label className="studio-field"><span>停顿判定时长</span><AppSelect ariaLabel="停顿判定时长" value={String(speechSettings.vad_silence_ms)} onChange={(value) => setSpeechSettings((current) => ({ ...current, vad_silence_ms: Number(value) }))} size="lg" options={[1500, 2000, 3000].map((value) => ({ value: String(value), label: `${value} ms` }))} /></label>
              {speechFeedback && <div className={`studio-alert ${speechFeedbackOk ? "is-success" : "is-danger"}`} role={speechFeedbackOk ? "status" : "alert"}>{speechFeedback}</div>}
              <button className="button button-primary settings-speech-save" disabled={speechSaving} onClick={() => void saveSpeechSettings()} type="button">{speechSaving ? "正在保存…" : "保存语音配置"}</button>
            </div>
          </section>
        </div>
      )}
      {modelDialogOpen && <div className="career-modal-backdrop" onMouseDown={() => setModelDialogOpen(false)}>
        <section aria-label={editingModel ? "编辑模型配置" : "添加自定义模型"} aria-modal="true" className="settings-model-dialog" onMouseDown={(event) => event.stopPropagation()} role="dialog">
          <header><div><h2>{editingModel ? "编辑模型配置" : "添加自定义模型"}</h2><p>连接任意兼容 OpenAI API 的服务。</p></div><button aria-label="关闭" onClick={() => setModelDialogOpen(false)} type="button"><X size={17} /></button></header>
          <div className="settings-provider-presets">{MODEL_PRESETS.map((preset) => <button className={modelDraft.base_url.replace(/\/$/, "") === preset.base_url.replace(/\/$/, "") ? "is-active" : ""} key={preset.name} type="button" onClick={() => setModelDraft((draft) => ({ ...draft, base_url: preset.base_url, model_fast: draft.model_fast || preset.model, name: draft.name || preset.name }))}>{preset.name}</button>)}</div>
          <form className="settings-model-form" onSubmit={(event) => void saveModel(event)}>
            <label className="studio-field"><span>配置名称</span><input required value={modelDraft.name} onChange={(event) => setModelDraft({ ...modelDraft, name: event.target.value })} /></label>
            <label className="studio-field"><span>API Base URL</span><input required type="url" placeholder="https://api.openai.com/v1" value={modelDraft.base_url} onChange={(event) => setModelDraft({ ...modelDraft, base_url: event.target.value })} /></label>
            <label className="studio-field"><span>API Key</span><span className="settings-model-key"><input type={showApiKey ? "text" : "password"} autoComplete="new-password" placeholder={editingModel ? "留空保留当前密钥" : "输入 API Key"} value={modelDraft.api_key} onChange={(event) => setModelDraft({ ...modelDraft, api_key: event.target.value })} /><button aria-label={showApiKey ? "隐藏 API Key" : "显示 API Key"} onClick={() => setShowApiKey((shown) => !shown)} type="button">{showApiKey ? <EyeOff size={15} /> : <Eye size={15} />}</button></span></label>
            <div className="studio-field-row"><label className="studio-field"><span>默认/快速模型</span><input required placeholder="例如 gpt-4o-mini" value={modelDraft.model_fast} onChange={(event) => setModelDraft({ ...modelDraft, model_fast: event.target.value })} /></label><label className="studio-field"><span>深度模型（可选）</span><input placeholder="例如 gpt-4o" value={modelDraft.model_strong} onChange={(event) => setModelDraft({ ...modelDraft, model_strong: event.target.value })} /></label></div>
            <label className="settings-model-active-check"><input type="checkbox" checked={modelDraft.set_active} onChange={(event) => setModelDraft({ ...modelDraft, set_active: event.target.checked })} />保存后立即设为当前使用模型</label>
            {modelFeedback && <div className={`studio-alert ${modelFeedback.ok ? "is-success" : "is-danger"}`} role="status">{modelFeedback.text}</div>}
            <footer><button className="button button-secondary" disabled={modelPingBusy === "draft" || !modelDraft.base_url || !modelDraft.model_fast} onClick={() => void testModel()} type="button">{modelPingBusy === "draft" ? "测试中…" : "先测连通性"}</button><button className="button button-primary" disabled={modelBusy} type="submit">{modelBusy ? "保存中…" : "保存模型"}</button></footer>
          </form>
        </section>
      </div>}
    </div>
  );
}
