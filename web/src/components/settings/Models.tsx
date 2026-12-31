"use client";

import { useState, type FormEvent } from "react";
import { Check, Cloud, Pencil, Plus, Radio, Server, Trash2 } from "lucide-react";
import { Dialog, Loading, Notice } from "@/components/kit";
import { save, useAction, useResource, ConfirmRemoval } from "@/components/career/workflow";
import s from "./settings.module.css";
import TrialPanel from "./TrialPanel";

type Model = {
  id: string;
  name: string;
  model_fast: string;
  model_strong?: string;
  base_url?: string;
  base_url_host: string;
  api_key_masked?: string;
  api_key_configured: boolean;
  reasoning_effort?: string | null;
  llm_provider?: string;
};
type Catalog = { active_profile_id: string; default_profile: Model; profiles: Model[] };
type Ping = { ok: boolean; model: string; latency_ms: number; reply_preview?: string; error?: string };
const path = "/settings/models";
const empty = { name: "", base_url: "", model_fast: "", model_strong: "", reasoning_effort: "" };
const preset = {
  name: "硅基流动",
  base_url: "https://api.siliconflow.cn/v1",
  model_fast: "Qwen/Qwen2.5-7B-Instruct",
  model_strong: "Qwen/Qwen2.5-72B-Instruct",
  reasoning_effort: "",
};

function Probe({ result }: { result: Ping }) {
  if (!result.ok) return <Notice>连接失败，请核对接口地址、模型名称与密钥。{result.error}</Notice>;
  return (
    <div className={s.result} role="status">
      <strong>
        连接成功 · {result.model} · {result.latency_ms} ms
      </strong>
      {result.reply_preview && <p>{result.reply_preview}</p>}
    </div>
  );
}

function ModelDialog({
  profile,
  close,
  done,
}: {
  profile?: Model;
  close: () => void;
  done: (catalog: Catalog) => void;
}) {
  const action = useAction();
  const [draft, setDraft] = useState(() =>
    profile
      ? {
          name: profile.name,
          base_url: profile.base_url ?? "",
          model_fast: profile.model_fast,
          model_strong: profile.model_strong ?? "",
          reasoning_effort: profile.reasoning_effort ?? "",
        }
      : empty,
  );
  const [key, setKey] = useState("");
  const [clear, setClear] = useState(false);
  const [activate, setActivate] = useState(true);
  const [testing, setTesting] = useState(false);
  const [ping, setPing] = useState<Ping>();
  const endpoint = draft.base_url.trim().replace(/\/+$/, "");
  const keepingKey = !!profile?.api_key_configured && !key.trim() && !clear;
  const newEndpoint = keepingKey && endpoint !== profile?.base_url;
  function clearFeedback() {
    setPing(undefined);
    action.clear();
  }
  function field(id: keyof typeof empty, label: string, placeholder: string, required = false) {
    return (
      <label className="field">
        {label}
        <input
          type={id === "base_url" ? "url" : "text"}
          data-initial-focus={id === "name" ? "" : undefined}
          maxLength={id === "base_url" ? 500 : id === "name" ? 100 : id === "reasoning_effort" ? 20 : 200}
          autoComplete="off"
          required={required}
          placeholder={placeholder}
          value={draft[id]}
          spellCheck={false}
          onChange={(e) => {
            clearFeedback();
            setDraft({ ...draft, [id]: e.target.value });
          }}
        />
      </label>
    );
  }
  function handle(check: boolean) {
    setTesting(check);
    setPing(undefined);
    void action.run(async () => {
      const values = Object.fromEntries(
        Object.entries(draft).map(([field, value]) => [field, value.trim()]),
      );
      if (!values.model_fast || (!check && !values.name)) throw new Error("请填写配置名称和快速模型");
      if (!/^https?:\/\//i.test(endpoint)) throw new Error("请提供包含 http 或 https 的完整接口地址");
      if (newEndpoint) throw new Error("修改接口地址后，请重新输入密钥或选择清除原密钥");
      const api_key = clear ? "" : key.trim() || undefined;
      if (check) {
        if (keepingKey && profile?.model_fast !== values.model_fast)
          throw new Error("测试新模型需要输入密钥，也可以保存配置后再测试");
        const payload = keepingKey
          ? { profile_id: profile?.id }
          : { base_url: endpoint, api_key, model: values.model_fast };
        setPing(await save<Ping>("/settings/ai-ping", "POST", payload));
        return;
      }
      const payload = {
        ...values,
        api_key,
        model_strong: values.model_strong || values.model_fast,
        reasoning_effort: values.reasoning_effort || null,
        ...(!profile && { set_active: activate }),
      };
      done(
        await save<Catalog>(
          profile ? path + "/" + profile.id : path,
          profile ? "PATCH" : "POST",
          payload,
        ),
      );
    });
  }
  return (
    <Dialog
      wide
      title={profile ? "修改模型配置" : "添加自定义模型"}
      onClose={() => !action.busy && close()}
    >
      <form
        className="stack"
        onSubmit={(event: FormEvent<HTMLFormElement>) => {
          event.preventDefault();
          handle(false);
        }}
      >
        <fieldset className="stack" disabled={action.busy}>
          {!profile && (
            <div className="row">
              <span className="muted">快速填入</span>
              <button
                className="button secondary"
                type="button"
                onClick={() => {
                  setDraft(preset);
                  setKey("");
                  clearFeedback();
                }}
              >
                硅基流动
              </button>
            </div>
          )}
          {field("name", "配置名称", "给这个连接取个名字", true)}
          {field("base_url", "接口地址", "https://api.example.com/v1", true)}
          <label className="field">
            API 密钥
            <input
              autoComplete="new-password"
              type="password"
              disabled={clear}
              value={key}
              onChange={(e) => {
                setKey(e.target.value);
                clearFeedback();
              }}
              placeholder={
                profile?.api_key_configured
                  ? "已保存 " + profile.api_key_masked + "，留空保留原密钥"
                  : "无密钥的本地服务可留空"
              }
            />
          </label>
          {profile?.api_key_configured && (
            <label className={s.check}>
              <input
                type="checkbox"
                checked={clear}
                onChange={(e) => {
                  setClear(e.target.checked);
                  setKey("");
                  clearFeedback();
                }}
              />
              清除原密钥
            </label>
          )}
          <div className={s.pair}>
            {field("model_fast", "快速模型", "模型标识", true)}
            {field("model_strong", "推理模型", "留空使用快速模型")}
          </div>
          {field("reasoning_effort", "推理强度", "可选，按服务商要求填写")}
          {!profile && (
            <label className={s.check}>
              <input type="checkbox" checked={activate} onChange={(e) => setActivate(e.target.checked)} />
              保存后立即启用
            </label>
          )}
        </fieldset>
        {ping && <Probe result={ping} />}
        {action.error && <Notice>{action.error}</Notice>}
        <div className={s.footer}>
          <button
            className="button secondary"
            type="button"
            onClick={() => handle(true)}
            disabled={action.busy}
          >
            {action.busy && testing ? "测试中…" : "测试连接"}
          </button>
          <button className="button" type="submit" disabled={action.busy}>
            {action.busy && !testing ? "保存中…" : "保存模型"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}

export default function Models() {
  const endpoint = useResource<Catalog>(path);
  const [current, setCurrent] = useState<Catalog>();
  const catalog = current ?? endpoint.data;
  const [editor, setEditor] = useState<Model | "new">();
  const [deleting, setDeleting] = useState<Model>();
  const [testing, setTesting] = useState<string>();
  const [result, setResult] = useState<{ id: string; ping: Ping }>();
  const [message, setMessage] = useState("");
  const task = useAction();
  function updated(data: Catalog, message: string) {
    if (data.profiles && data.default_profile) setCurrent(data);
    else {
      setCurrent(undefined);
      endpoint.reload();
    }
    setEditor(undefined);
    setDeleting(undefined);
    setResult(undefined);
    setMessage(message);
    task.clear();
  }
  function test(id: string) {
    setTesting(id);
    setResult(undefined);
    setMessage("");
    void task.run(async () => {
      try {
        setResult({ id, ping: await save<Ping>("/settings/ai-ping", "POST", { profile_id: id }) });
      } finally {
        setTesting(undefined);
      }
    });
  }
  const disabled = task.busy || endpoint.pending;
  return (
    <section className="stack">
      <header className="between">
        <div>
          <h2>模型配置</h2>
          <p className="muted">简历分析、模拟面试和资料对话将使用已启用的模型。</p>
        </div>
        <button className="button" disabled={disabled || !catalog} onClick={() => setEditor("new")}>
          <Plus size={16} />
          添加自定义模型
        </button>
      </header>
      <TrialPanel />
      {endpoint.pending && !catalog && <Loading />}
      {endpoint.error && <Notice retry={endpoint.reload}>{endpoint.error}</Notice>}
      {task.error && <Notice>{task.error}</Notice>}
      {message && (
        <span role="status" className={s.feedback}>
          {message}
        </span>
      )}
      {catalog && (
        <div className={"panel " + s.entries}>
          {[catalog.default_profile, ...catalog.profiles].map((profile) => {
            const system = profile.id === "default";
            const active = profile.id === catalog.active_profile_id;
            return (
              <article key={profile.id} className="stack">
                <div className="between">
                  <div className="row">
                    <span className={s.icon}>{system ? <Server size={18} /> : <Cloud size={18} />}</span>
                    <h3>{profile.name}</h3>
                    {active && (
                      <span className="badge">
                        <Check size={13} />
                        当前使用
                      </span>
                    )}
                  </div>
                  {!system && (
                    <div className="row">
                      <button
                        className="icon-button"
                        aria-label={"编辑" + profile.name}
                        onClick={() => setEditor(profile)}
                        disabled={disabled}
                      >
                        <Pencil size={16} />
                      </button>
                      <button
                        className="icon-button"
                        aria-label={"删除" + profile.name}
                        onClick={() => setDeleting(profile)}
                        disabled={disabled}
                      >
                        <Trash2 size={16} />
                      </button>
                    </div>
                  )}
                </div>
                <dl className={s.meta}>
                  <div>
                    <dt>服务地址</dt>
                    <dd>
                      {profile.llm_provider === "mock"
                        ? "模拟服务"
                        : profile.base_url_host || profile.base_url || "由系统管理"}
                    </dd>
                  </div>
                  <div>
                    <dt>快速模型</dt>
                    <dd>{profile.model_fast}</dd>
                  </div>
                  <div>
                    <dt>推理模型</dt>
                    <dd>{profile.model_strong || profile.model_fast}</dd>
                  </div>
                  <div>
                    <dt>密钥</dt>
                    <dd>
                      {profile.api_key_masked || (profile.api_key_configured ? "已配置" : "未配置")}
                    </dd>
                  </div>
                </dl>
                <div className="row">
                  <button
                    className="button secondary"
                    disabled={disabled}
                    onClick={() => test(profile.id)}
                  >
                    <Radio size={16} />
                    {testing === profile.id ? "测试中…" : "测试连接"}
                  </button>
                  {!active && (
                    <button
                      className="button ghost"
                      disabled={disabled}
                      onClick={() =>
                        task.run(async () => {
                          updated(
                            await save<Catalog>(path + "/active", "POST", { profile_id: profile.id }),
                            "已启用 " + profile.name,
                          );
                        })
                      }
                    >
                      设为当前
                    </button>
                  )}
                </div>
                {result?.id === profile.id && <Probe result={result.ping} />}
              </article>
            );
          })}
        </div>
      )}
      {editor && (
        <ModelDialog
          profile={editor === "new" ? undefined : editor}
          close={() => setEditor(undefined)}
          done={(data) => updated(data, "模型配置已保存")}
        />
      )}
      {deleting && (
        <ConfirmRemoval
          title={"删除「" + deleting.name + "」？"}
          detail={
            deleting.id === catalog?.active_profile_id
              ? "删除当前配置后，将切换回系统默认模型。"
              : "此连接和密钥将从账户中移除。"
          }
          close={() => setDeleting(undefined)}
          remove={async () =>
            updated(await save<Catalog>(path + "/" + deleting.id, "DELETE"), "已删除模型配置")
          }
        />
      )}
    </section>
  );
}
