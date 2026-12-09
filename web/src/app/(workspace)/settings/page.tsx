"use client";

import {
  Activity,
  CheckCircle2,
  Cpu,
  Database,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Trash2,
  UserCog,
} from "lucide-react";
import { useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";

import { ApiError, apiRequest } from "@/lib/api";
import { loadAuthSession, saveAuthSession } from "@/lib/auth";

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
  const [tab, setTab] = useState<"profile" | "memory" | "issues">("profile");
  const [profile, setProfile] = useState<UserProfile | null>(null);
  const [aiStatus, setAiStatus] = useState<AiStatus | null>(null);
  const [pingResult, setPingResult] = useState<AiPingResult | null>(null);
  const [sources, setSources] = useState<MemorySourceItem[]>([]);
  const [issues, setIssues] = useState<MemoryIssueItem[]>([]);

  const [name, setName] = useState("");
  const [targetRole, setTargetRole] = useState("backend");
  const [targetLevel, setTargetLevel] = useState("campus");
  const [busy, setBusy] = useState(false);
  const [pingBusy, setPingBusy] = useState(false);
  const [recomputeBusy, setRecomputeBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadAll = useCallback(async (accessToken: string) => {
    try {
      const [me, status, sourceList, issueList] = await Promise.all([
        apiRequest<UserProfile>("/auth/me", { accessToken }),
        apiRequest<AiStatus>("/settings/ai-status", { accessToken }),
        apiRequest<MemorySourceItem[]>("/memory/sources", { accessToken }),
        apiRequest<MemoryIssueItem[]>("/memory/issues", { accessToken }),
      ]);
      setProfile(me);
      setName(me.name);
      setTargetRole(me.target_role || "backend");
      setTargetLevel(me.target_level || "campus");
      setAiStatus(status);
      setSources(sourceList);
      setIssues(issueList);
      setError(null);
    } catch (cause) {
      setError(cause instanceof ApiError ? cause.message : "设置信息加载失败");
    }
  }, []);

  useEffect(() => {
    const session = loadAuthSession();
    if (!session) {
      router.replace("/login");
      return;
    }
    setToken(session.access_token);
    void loadAll(session.access_token);
  }, [loadAll, router]);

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

  async function testAiConnection() {
    if (!token || pingBusy) return;
    setPingBusy(true);
    setPingResult(null);
    try {
      const result = await apiRequest<AiPingResult>("/settings/ai-ping", {
        method: "POST",
        accessToken: token,
      });
      setPingResult(result);
    } catch (cause) {
      setPingResult({
        ok: false,
        provider: aiStatus?.llm_provider || "unknown",
        model: aiStatus?.llm_model_fast || "unknown",
        latency_ms: 0,
        error: cause instanceof Error ? cause.message : "连通性测试失败",
      });
    } finally {
      setPingBusy(false);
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

  return (
    <div className="studio-page">
      <div className="workspace-compact-bar is-start">
        <div className="studio-tabs" role="tablist" aria-label="设置分组">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "profile"}
            onClick={() => setTab("profile")}
          >
            <UserCog size={15} /> 目标与模型
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "memory"}
            onClick={() => setTab("memory")}
          >
            <Database size={15} /> 记忆来源 ({sources.length})
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "issues"}
            onClick={() => setTab("issues")}
          >
            <ShieldCheck size={15} /> 问题清单 ({issues.length})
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

      {tab === "profile" && (
        <div className="settings-two-col">
          <section className="studio-card">
            <div className="studio-card-head">
              <div>
                <p className="workspace-eyebrow">CAREER PROFILE</p>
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
                  <select value={targetRole} onChange={(e) => setTargetRole(e.target.value)}>
                    {ROLE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="studio-field">
                  <span>目标职级</span>
                  <select value={targetLevel} onChange={(e) => setTargetLevel(e.target.value)}>
                    {LEVEL_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <button className="button button-primary" type="submit" disabled={busy}>
                {busy ? "保存中…" : "保存目标设置"}
              </button>
            </form>
          </section>

          <section className="studio-card">
            <div className="studio-card-head">
              <div>
                <p className="workspace-eyebrow">AI ENGINE STATUS</p>
                <h2>实时大模型连接状态</h2>
              </div>
              <span
                className={
                  aiStatus?.llm_provider === "openai_compatible"
                    ? "studio-badge is-mastered"
                    : "studio-badge is-warning"
                }
              >
                <Cpu size={13} />
                {aiStatus?.llm_provider === "openai_compatible" ? "实时模型已接入" : "本地 Mock 模式"}
              </span>
            </div>

            {aiStatus && (
              <dl className="settings-kv-grid">
                <div>
                  <dt>推理引擎服务商</dt>
                  <dd>{aiStatus.llm_host || aiStatus.llm_provider}</dd>
                </div>
                <div>
                  <dt>快速模型 (Fast)</dt>
                  <dd className="mono">{aiStatus.llm_model_fast}</dd>
                </div>
                <div>
                  <dt>深度模型 (Strong)</dt>
                  <dd className="mono">{aiStatus.llm_model_strong}</dd>
                </div>
                <div>
                  <dt>语音服务状态</dt>
                  <dd>{aiStatus.speech_provider === "dashscope" ? "DashScope 实时语音" : "本地语音兼容模式"}</dd>
                </div>
              </dl>
            )}

            <div className="settings-ping-box">
              <button
                className="button button-primary"
                type="button"
                disabled={pingBusy}
                onClick={() => void testAiConnection()}
              >
                <Activity size={15} />
                {pingBusy ? "正在向模型发送探测…" : "一键测试 AI 模型连通性"}
              </button>
              {pingResult && (
                <div
                  className={pingResult.ok ? "studio-alert is-success" : "studio-alert is-danger"}
                  role="status"
                >
                  {pingResult.ok ? (
                    <span>
                      连通成功 · 模型 <b className="mono">{pingResult.model}</b> · 耗时{" "}
                      <b className="mono">{pingResult.latency_ms}ms</b> · 回复「
                      {pingResult.reply_preview}」
                    </span>
                  ) : (
                    <span>连通失败：{pingResult.error}</span>
                  )}
                </div>
              )}
            </div>
          </section>
        </div>
      )}

      {tab === "memory" && (
        <section className="studio-card">
          <div className="studio-card-head">
            <div>
              <p className="workspace-eyebrow">EVIDENCE SOURCES</p>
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
              <p className="workspace-eyebrow">TRACKED ISSUES</p>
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
    </div>
  );
}
