"use client";

import { useState, type FormEvent } from "react";
import { AudioLines, Mic, Volume2 } from "lucide-react";
import type { SpeechSettings as Config } from "@/lib/types";
import { Loading, Notice } from "@/components/kit";
import { save, useAction, useResource } from "@/components/career/workflow";
import s from "./settings.module.css";

const providers = [
  ["browser", "浏览器原生语音", "取决于浏览器支持"],
  ["openai_compatible", "OpenAI 兼容 ASR", "使用自定义接口"],
  ["dashscope", "阿里云 DashScope", "使用云端识别模型"],
  ["local_sensevoice", "本地开源识别", "SenseVoice / FunASR"],
] as const;
const voices: Record<string, string> = {
  "zh-CN-YunxiNeural": "云希",
  "zh-CN-XiaoxiaoNeural": "晓晓",
  "zh-CN-YunjianNeural": "云健",
  "zh-CN-XiaoyiNeural": "晓伊",
  "zh-CN-YunyangNeural": "云扬",
};
const path = "/settings/speech";

function InterviewAudio({ draft, patch }: { draft: Config; patch: (changes: Partial<Config>) => void }) {
  const available = draft.qwen_available;
  return (
    <section className="panel stack">
      <div className="row">
        <span className={s.icon}>
          <AudioLines size={18} />
        </span>
        <h2>模拟面试 · 千问实时语音</h2>
      </div>
      {available ? (
        <p className="muted">
          听写会将麦克风音频发送给阿里云百炼，朗读只发送当前题目。按使用量计费，费用由服务端账号承担。
        </p>
      ) : draft.qwen_dictation || draft.qwen_read_aloud ? (
        <p className="muted">当前账号暂未开通。关闭对应选项后，面试会使用下方的常规语音设置。</p>
      ) : (
        <p className="muted">当前账号暂未开通千问实时语音，可使用下方的常规语音服务。</p>
      )}
      <div className={s.pair}>
        <label className={s.check}>
          <input
            type="checkbox"
            disabled={!available && !draft.qwen_dictation}
            checked={!!draft.qwen_dictation}
            onChange={(e) => patch({ qwen_dictation: e.target.checked })}
          />
          实时听写
        </label>
        <label className={s.check}>
          <input
            type="checkbox"
            disabled={!available && !draft.qwen_read_aloud}
            checked={!!draft.qwen_read_aloud}
            onChange={(e) => patch({ qwen_read_aloud: e.target.checked })}
          />
          流式朗读
        </label>
      </div>
      <small className="muted">单次听写最长 3 分钟，默认先核对草稿。上传录音复盘仍使用常规转写设置。</small>
    </section>
  );
}

function Controls({ initial, saved }: { initial: Config; saved: (value: Config) => void }) {
  const task = useAction();
  const [draft, setDraft] = useState(initial);
  const [key, setKey] = useState("");
  const [clear, setClear] = useState(false);
  const [ok, setOk] = useState(false);
  const provider = draft.asr_provider;
  const cloud = provider === "openai_compatible";
  const dash = provider === "dashscope";
  const local = provider === "local_sensevoice";
  const configured = dash ? initial.dashscope_api_key_configured : initial.asr_api_key_configured;
  const mask = dash ? initial.dashscope_api_key_masked : initial.asr_api_key_masked;
  const voiceIds = Array.from(
    new Set([...(draft.available_voices ?? Object.keys(voices)), draft.tts_voice]),
  ).filter(Boolean);
  const rates = Array.from(
    new Set(["-20%", "-10%", "+0%", "+10%", "+20%", "+30%", draft.tts_rate]),
  ).filter(Boolean);
  function clearMessage() {
    task.clear();
    setOk(false);
  }
  function patch(changes: Partial<Config>) {
    clearMessage();
    setDraft({ ...draft, ...changes });
  }
  function resetKey() {
    setKey("");
    setClear(false);
  }
  function field(
    id: "asr_base_url" | "asr_model" | "local_asr_url" | "local_asr_model" | "dashscope_model",
    label: string,
    placeholder: string,
  ) {
    const url = id.endsWith("url");
    return (
      <label className="field">
        {label}
        <input
          value={draft[id] ?? ""}
          onChange={(e) => patch({ [id]: e.target.value })}
          type={url ? "url" : "text"}
          maxLength={url ? 500 : 200}
          placeholder={placeholder}
          autoComplete="off"
          spellCheck={false}
          required
        />
      </label>
    );
  }
  function submit(event: FormEvent) {
    event.preventDefault();
    setOk(false);
    void task.run(async () => {
      if (
        cloud &&
        configured &&
        !key.trim() &&
        !clear &&
        initial.asr_base_url !== draft.asr_base_url.trim()
      )
        throw new Error("接口地址已更改，请重新输入密钥或清除原密钥");
      const secret = key.trim() || undefined;
      const common = {
        qwen_dictation: draft.qwen_dictation && !draft.qwen_available ? undefined : draft.qwen_dictation,
        qwen_read_aloud: draft.qwen_read_aloud && !draft.qwen_available ? undefined : draft.qwen_read_aloud,
        asr_provider: provider,
        tts_provider: draft.tts_provider,
        auto_vad: draft.auto_vad,
        ...(draft.auto_vad && { vad_silence_ms: draft.vad_silence_ms }),
        ...(draft.tts_provider === "edge_tts" && {
          tts_voice: draft.tts_voice,
          tts_rate: draft.tts_rate,
        }),
      };
      const details = cloud
        ? {
            asr_base_url: draft.asr_base_url.trim(),
            asr_model: draft.asr_model.trim(),
            asr_api_key: secret,
            clear_asr_api_key: clear,
          }
        : dash
          ? {
              dashscope_model: draft.dashscope_model.trim(),
              dashscope_api_key: secret,
              clear_dashscope_api_key: clear,
            }
          : local
            ? { local_asr_url: draft.local_asr_url.trim(), local_asr_model: draft.local_asr_model.trim() }
            : {};
      const updated = await save<Config>(path, "PUT", { ...common, ...details });
      const next = updated.asr_provider ? updated : draft;
      setDraft(next);
      saved(next);
      resetKey();
      setOk(true);
    });
  }
  return (
    <form className="stack" onSubmit={submit}>
      <fieldset className="stack" disabled={task.busy}>
        <InterviewAudio draft={draft} patch={patch} />
        <section className="panel stack">
          <div className="row">
            <span className={s.icon}>
              <Mic size={18} />
            </span>
            <h2>常规转写</h2>
          </div>
          <div className={s.choices} role="radiogroup" aria-label="语音识别引擎">
            {providers.map(([id, name, description]) => (
              <label key={id}>
                <input
                  type="radio"
                  name="asr"
                  checked={id === provider}
                  onChange={() => {
                    resetKey();
                    patch({ asr_provider: id });
                  }}
                />
                <span>
                  <strong>{name}</strong>
                  <small>{description}</small>
                </span>
              </label>
            ))}
          </div>
          {cloud && (
            <>
              <div className="row">
                <span className="muted">快速填入</span>
                <button
                  type="button"
                  className="button secondary"
                  onClick={() => {
                    resetKey();
                    patch({
                      asr_base_url: "https://api.siliconflow.cn/v1",
                      asr_model: "FunAudioLLM/SenseVoiceSmall",
                    });
                  }}
                >
                  硅基流动
                </button>
              </div>
              <div className={s.pair}>
                {field("asr_base_url", "识别接口地址", "https://api.example.com/v1")}
                {field("asr_model", "识别模型", "模型标识")}
              </div>
            </>
          )}
          {dash && field("dashscope_model", "DashScope 识别模型", "paraformer-v2")}
          {local && (
            <div className={s.pair}>
              {field("local_asr_url", "本地识别地址", "http://localhost:8001")}
              {field("local_asr_model", "本地模型", "SenseVoiceSmall")}
            </div>
          )}
          {(cloud || dash) && (
            <>
              <label className="field">
                识别服务密钥
                <input
                  type="password"
                  maxLength={2000}
                  autoComplete="new-password"
                  placeholder={configured ? "已保存 " + mask + "，留空保留原密钥" : "API Key"}
                  value={key}
                  disabled={clear}
                  onChange={(e) => {
                    clearMessage();
                    setKey(e.target.value);
                  }}
                />
              </label>
              {configured && (
                <label className={s.check}>
                  <input
                    type="checkbox"
                    checked={clear}
                    onChange={(e) => {
                      clearMessage();
                      setKey("");
                      setClear(e.target.checked);
                    }}
                  />
                  清除原密钥
                </label>
              )}
            </>
          )}
        </section>
        <div className={s.pair}>
          <section className="panel stack">
            <div className="row">
              <span className={s.icon}>
                <Volume2 size={18} />
              </span>
              <h2>常规朗读</h2>
            </div>
            <label className="field">
              朗读引擎
              <select
                value={draft.tts_provider}
                onChange={(e) => patch({ tts_provider: e.target.value as Config["tts_provider"] })}
              >
                <option value="browser">浏览器原生朗读</option>
                <option value="edge_tts">Edge TTS</option>
              </select>
            </label>
            {draft.tts_provider === "edge_tts" ? (
              <div className={s.pair}>
                <label className="field">
                  声音
                  <select value={draft.tts_voice} onChange={(e) => patch({ tts_voice: e.target.value })}>
                    {voiceIds.map((id) => (
                      <option key={id} value={id}>
                        {voices[id] ?? id}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="field">
                  语速
                  <select value={draft.tts_rate} onChange={(e) => patch({ tts_rate: e.target.value })}>
                    {rates.map((rate) => (
                      <option key={rate} value={rate}>
                        {rate === "+0%" ? "正常" : rate}
                      </option>
                    ))}
                  </select>
                </label>
              </div>
            ) : (
              <p className="muted">使用当前设备提供的朗读声音。</p>
            )}
          </section>
          <section className="panel stack">
            <div className="row">
              <span className={s.icon}>
                <AudioLines size={18} />
              </span>
              <h2>结束录音</h2>
            </div>
            <label className={s.check}>
              <input
                type="checkbox"
                checked={draft.auto_vad}
                onChange={(e) => patch({ auto_vad: e.target.checked })}
              />
              停顿后自动结束
            </label>
            {draft.auto_vad && (
              <label className="field">
                等待时长（毫秒）
                <input
                  type="number"
                  required
                  min="200"
                  max="10000"
                  value={Number.isFinite(draft.vad_silence_ms) ? draft.vad_silence_ms : ""}
                  onChange={(e) => patch({ vad_silence_ms: e.target.valueAsNumber })}
                />
              </label>
            )}
            <p className="muted">
              {draft.auto_vad
                ? "可设置 200 到 10,000 毫秒。思考时常停顿，可以适当延长。"
                : "回答完毕后，手动结束录音。"}
            </p>
          </section>
        </div>
      </fieldset>
      {task.error && <Notice>{task.error}</Notice>}
      <div className={s.footer}>
        {ok && (
          <span className={s.feedback} role="status">
            语音配置已保存
          </span>
        )}
        <button className="button" disabled={task.busy}>
          {task.busy ? "保存中…" : "保存语音配置"}
        </button>
      </div>
    </form>
  );
}

export default function Speech() {
  const config = useResource<Config>(path);
  const [current, setCurrent] = useState<Config>();
  const initial = current ?? config.data;
  if (config.error) return <Notice retry={config.reload}>{config.error}</Notice>;
  if (!initial) return <Loading />;
  return <Controls initial={initial} saved={setCurrent} />;
}
