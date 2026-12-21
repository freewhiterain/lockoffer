// @vitest-environment jsdom
import React from "react";
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import VoiceAnswer from "@/components/interviews/VoiceAnswer";
import { startDictation } from "@/lib/dictation";
import { playQuestionAudio } from "@/lib/questionAudio";
import type { SpeechSettings } from "@/lib/types";

vi.mock("@/lib/dictation", () => ({ startDictation: vi.fn() }));
vi.mock("@/lib/questionAudio", () => ({ playQuestionAudio: vi.fn() }));

afterEach(() => {
  cleanup();
  vi.resetAllMocks();
  vi.unstubAllGlobals();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function voiceProps(automatic?: { current: string | null }) {
  return {
    target: { sessionId: "session", turnId: "turn", step: 1 },
    lastRead: automatic ?? { current: null },
    question: "你负责什么？",
    preferences: { autoRead: !!automatic, autoSubmit: true },
    busy: false,
    draft: "先说明背景",
    submit: vi.fn(),
    setDraft: vi.fn(),
    onActive: vi.fn(),
    updatePreferences: vi.fn(),
  };
}

function mount(
  settings: Partial<SpeechSettings> = {},
  response?: Promise<Response>,
  automatic?: { current: string | null },
) {
  const config = { asr_provider: "browser", tts_provider: "browser", auto_vad: true, ...settings };
  const request = vi.fn((_path: string, _options: RequestInit) => response);
  vi.stubGlobal("fetch", (path: string, options: RequestInit) =>
    path.endsWith("/settings/speech")
      ? Promise.resolve(Response.json({ data: config }))
      : request(path, options),
  );
  const props = voiceProps(automatic);
  return { ...props, request, ...render(<VoiceAnswer {...props} />) };
}

async function start() {
  await screen.findByText(/浏览器识别|语音服务转写|千问实时听写/);
  fireEvent.click(screen.getByRole("button", { name: "开始录音" }));
}

function installRecognition() {
  const instances: Recognition[] = [];
  class Recognition {
    onstart?: () => void;
    onerror?: () => void;
    onend?: () => void;
    onresult?: (event: object) => void;
    start() {
      instances.push(this);
      this.onstart?.();
    }
    stop = vi.fn();
    abort = vi.fn();
    result(final: string, interim = "") {
      const results = [
        { 0: { transcript: final }, isFinal: true },
        { 0: { transcript: interim }, isFinal: false },
      ].filter((item) => item[0].transcript);
      this.onresult?.({ results });
    }
  }
  vi.stubGlobal("SpeechRecognition", Recognition);
  return instances;
}

describe("千问面试语音", () => {
  const enabled = { qwen_available: true, qwen_dictation: true, qwen_read_aloud: true };

  function ready() {
    const data = { ...enabled, auto_vad: true, tts_provider: "browser" } as SpeechSettings;
    vi.stubGlobal("fetch", vi.fn());
    vi.mocked(playQuestionAudio).mockImplementation(() => new Promise(() => {}));
    return {
      ...voiceProps({ current: null }),
      speechState: { data, error: undefined, reload: vi.fn() },
    };
  }

  it.each([
    { readAloud: true, autoRead: true, autoSubmit: true, prepare: true },
    { readAloud: false, autoRead: true, autoSubmit: true, prepare: false },
    { readAloud: true, autoRead: false, autoSubmit: true, prepare: false },
    { readAloud: true, autoRead: true, autoSubmit: false, prepare: false },
  ])("听写预连接取决于千问朗读 $readAloud、自动读题 $autoRead 和自动提交 $autoSubmit",
    async ({ readAloud, autoRead, autoSubmit, prepare }) => {
      const props = ready();
      props.speechState.data.qwen_read_aloud = readAloud;
      vi.mocked(startDictation).mockImplementationOnce(() => new Promise(() => {}));
      render(<VoiceAnswer {...props} preferences={{ autoRead, autoSubmit }} />);
      await start();
      expect(startDictation).toHaveBeenCalledExactlyOnceWith(
        props.target, expect.objectContaining({ prepareReadAloud: prepare }),
      );
    },
  );

  it("复用已加载的设置，严格模式与配置重渲染不会打断或重复合成", async () => {
    const props = ready();
    const view = render(<VoiceAnswer {...props} />, { reactStrictMode: true });
    await screen.findByRole("button", { name: "停止朗读" });
    const signal = vi.mocked(playQuestionAudio).mock.calls[0][1];
    const speechState = { ...props.speechState, data: { ...props.speechState.data, auto_vad: false } };
    view.rerender(<VoiceAnswer {...props} speechState={speechState} />);
    expect(fetch).not.toHaveBeenCalled();
    expect(signal.aborted).toBe(false);
    expect(playQuestionAudio).toHaveBeenCalledOnce();
    view.rerender(<VoiceAnswer {...props} busy />);
    expect(signal.aborted).toBe(true);
    expect(screen.getByRole("button", { name: "朗读题目" })).toBeDisabled();
    view.rerender(<VoiceAnswer {...props} />);
    expect(screen.getByRole("button", { name: "朗读题目" })).toBeEnabled();
    expect(playQuestionAudio).toHaveBeenCalledOnce();
  });

  it("切走时丢弃尚未启动的自动朗读，不占用该题名额", async () => {
    const props = ready();
    const view = render(<VoiceAnswer {...props} />);
    await act(async () => view.unmount());
    expect(playQuestionAudio).not.toHaveBeenCalled();
    expect(props.lastRead.current).toBeNull();
    render(<VoiceAnswer {...props} />);
    await screen.findByRole("button", { name: "停止朗读" });
    expect(playQuestionAudio).toHaveBeenCalledOnce();
  });

  it("关闭再开启自动读题不会重复合成当前题，仍可手动重播", async () => {
    const props = ready();
    const view = render(<VoiceAnswer {...props} />);
    await screen.findByRole("button", { name: "停止朗读" });
    const calls = vi.mocked(playQuestionAudio).mock.calls;
    const muted = { ...props.preferences, autoRead: false };
    view.rerender(<VoiceAnswer {...props} preferences={muted} />);
    expect(calls[0][1].aborted).toBe(true);
    await act(async () => view.rerender(<VoiceAnswer {...props} />));
    expect(calls).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "朗读题目" }));
    expect(calls).toHaveLength(2);
    expect(calls[1][1].aborted).toBe(false);
  });

  it("连续追问和换题只保留当前播放，旧请求迟到的错误不会覆盖新题", async () => {
    const props = ready();
    const first = deferred<void>();
    vi.mocked(playQuestionAudio).mockImplementationOnce(async () => {
      await first.promise;
      throw new Error("旧题播放失败");
    });
    const view = render(<VoiceAnswer {...props} />);
    await screen.findByRole("button", { name: "停止朗读" });
    const calls = vi.mocked(playQuestionAudio).mock.calls;
    const followup = { ...props.target, step: 2 };
    view.rerender(<VoiceAnswer {...props} target={followup} question="结果如何？" />);
    expect(calls[0][1].aborted).toBe(true);
    await waitFor(() => expect(calls).toHaveLength(2));
    expect(calls[1][0]).toEqual(followup);
    const next = { ...props.target, turnId: "next", step: 0 };
    view.rerender(<VoiceAnswer {...props} target={next} question="遇到过什么问题？" />);
    expect(calls[1][1].aborted).toBe(true);
    await act(async () => first.resolve());
    expect(calls).toHaveLength(3);
    expect(calls[2][0]).toEqual(next);
    expect(calls[2][1].aborted).toBe(false);
    expect(screen.queryByText(/旧题播放失败/)).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "停止朗读" }));
    expect(calls[2][1].aborted).toBe(true);
  });

  it("录音初始化前先中断朗读，取消录音后保持安静", async () => {
    const props = ready();
    render(<VoiceAnswer {...props} />);
    await screen.findByRole("button", { name: "停止朗读" });
    const signal = vi.mocked(playQuestionAudio).mock.calls[0][1];
    const interrupted = vi.fn();
    vi.mocked(startDictation).mockImplementationOnce(async (_, options) => {
      interrupted(signal.aborted);
      options.onListening(vi.fn());
      return new Promise(() => {});
    });
    await start();
    expect(interrupted).toHaveBeenCalledExactlyOnceWith(true);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "取消录音" }));
    });
    expect(screen.getByRole("button", { name: "朗读题目" })).toBeEnabled();
    expect(playQuestionAudio).toHaveBeenCalledOnce();
  });

  it.each([true, false])("只在完整定稿后才允许自动提交，已定稿 %s", async (ok) => {
    const pending = deferred<{ text: string; warning?: string }>();
    vi.mocked(startDictation).mockImplementationOnce(async (_, options) => {
      options.onListening(options.onFinishing);
      options.onPreview("临时文字");
      return pending.promise;
    });
    const view = mount({ ...enabled, vad_silence_ms: 950 });
    await start();
    expect(startDictation).toHaveBeenCalledWith(view.target, expect.objectContaining({
      silenceMs: 950, autoVad: true,
    }));
    expect(screen.getByText(/实时字幕.*临时文字/)).toBeVisible();
    expect(view.setDraft).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /结束录音/ }));
    await act(async () => pending.resolve({ text: "已确认", warning: ok ? undefined : "请核对" }));
    expect(view.setDraft).toHaveBeenCalledExactlyOnceWith("先说明背景\n已确认");
    expect(view.submit).toHaveBeenCalledTimes(ok ? 1 : 0);
    expect(view.request).not.toHaveBeenCalled();
  });

  it("同一题和追问重新挂载不会重复扣费，手动朗读仍可打断", async () => {
    const lastRead = { current: null };
    vi.mocked(playQuestionAudio).mockImplementation(async () => new Promise(() => {}));
    const view = mount(enabled, undefined, lastRead);
    await screen.findByRole("button", { name: "停止朗读" });
    expect(playQuestionAudio).toHaveBeenCalledWith(view.target, expect.any(AbortSignal), true);
    const first = vi.mocked(playQuestionAudio).mock.calls[0][1];
    view.unmount();
    expect(first.aborted).toBe(true);
    mount(enabled, undefined, lastRead);
    await screen.findByText(/千问实时听写/);
    expect(playQuestionAudio).toHaveBeenCalledTimes(1);
    fireEvent.click(screen.getByRole("button", { name: "朗读题目" }));
    expect(playQuestionAudio).toHaveBeenCalledTimes(2);
    vi.mocked(startDictation).mockResolvedValue({ text: "" });
    await start();
    await waitFor(() => expect(vi.mocked(playQuestionAudio).mock.calls[1][1].aborted).toBe(true));
  });

  it("仅朗读时不预连接实时听写", async () => {
    const sessions = installRecognition();
    const view = mount({ ...enabled, qwen_dictation: false });
    await screen.findByText(/千问朗读/);
    fireEvent.click(screen.getByRole("button", { name: "朗读题目" }));
    await waitFor(() => expect(playQuestionAudio).toHaveBeenCalledExactlyOnceWith(
      view.target, expect.any(AbortSignal), false,
    ));
    await start();
    expect(sessions).toHaveLength(1);
    expect(startDictation).not.toHaveBeenCalled();
  });

  it("权限撤销后不自动切换供应商或请求麦克风", async () => {
    const sessions = installRecognition();
    const view = mount({ ...enabled, qwen_available: false, tts_provider: "edge_tts" });
    await screen.findByText(/千问实时听写/);
    fireEvent.click(screen.getByRole("button", { name: "朗读题目" }));
    await screen.findByText(/未开通/);
    await start();
    await screen.findByText(/未开通/);
    expect(startDictation).not.toHaveBeenCalled();
    expect(playQuestionAudio).not.toHaveBeenCalled();
    expect(view.request).not.toHaveBeenCalled();
    expect(sessions).toHaveLength(0);
  });
});

describe("浏览器实时字幕", () => {
  it("临时字幕可替换，停止后等到最终结果才合并和提交一次", async () => {
    const sessions = installRecognition();
    const view = mount();
    await start();
    const current = sessions[0];
    act(() => current.result("", "我父"));
    expect(screen.getByText(/实时字幕.*我父/)).toBeVisible();
    expect(view.setDraft).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: /结束录音/ }));
    expect(current.stop).toHaveBeenCalledOnce();
    expect(view.submit).not.toHaveBeenCalled();
    await act(async () => {
      current.result("我负责服务端");
      current.onend?.();
      current.onend?.();
    });
    expect(view.setDraft).toHaveBeenCalledExactlyOnceWith("先说明背景\n我负责服务端");
    expect(view.submit).toHaveBeenCalledExactlyOnceWith("先说明背景\n我负责服务端");
    expect(screen.queryByText(/实时字幕/)).not.toBeInTheDocument();
    expect(view.onActive).toHaveBeenLastCalledWith(false);
  });

  it.each(["", "第一句"])("结束时仍有临时词，只保留已确认部分 %s 并暂停自动提交", async (final) => {
    const sessions = installRecognition();
    const view = mount();
    await start();
    await act(async () => {
      sessions[0].result(final, "还在说");
      sessions[0].onend?.();
    });
    expect(screen.getByText(/未能定稿|手动提交/)).toBeVisible();
    if (final) expect(view.setDraft).toHaveBeenCalledExactlyOnceWith("先说明背景\n第一句");
    else expect(view.setDraft).not.toHaveBeenCalled();
    expect(view.submit).not.toHaveBeenCalled();
  });

  it("识别中断时保留定稿，丢弃临时词并等待用户核对", async () => {
    const sessions = installRecognition();
    const view = mount();
    await start();
    await act(async () => {
      sessions[0].result("已经确认", "没说完");
      sessions[0].onerror?.();
      sessions[0].onend?.();
    });
    expect(view.setDraft).toHaveBeenCalledExactlyOnceWith("先说明背景\n已经确认");
    expect(screen.getByText(/手动提交/)).toBeVisible();
    expect(view.submit).not.toHaveBeenCalled();
  });

  it("识别错误或主动取消后，旧回调不影响下一次录音", async () => {
    const sessions = installRecognition();
    const view = mount();
    await start();
    await act(async () => {
      sessions[0].result("", "意外中断");
      sessions[0].onerror?.();
      sessions[0].onend?.();
    });
    expect(screen.getByText(/语音识别中断/)).toBeVisible();
    await start();
    const stale = { ...sessions[1] };
    fireEvent.click(screen.getByRole("button", { name: "取消录音" }));
    await start();
    expect(sessions[1].abort).toHaveBeenCalledOnce();
    await act(async () => {
      stale.onresult?.({ results: [{ 0: { transcript: "过期" }, isFinal: true }] });
      stale.onend?.();
    });
    expect(screen.queryByText(/过期/)).not.toBeInTheDocument();
    expect(view.onActive).toHaveBeenLastCalledWith(true);
    expect(view.submit).not.toHaveBeenCalled();
    expect(view.setDraft).not.toHaveBeenCalled();
  });
});

function installRecorder() {
  const stop = vi.fn();
  const stream = { getTracks: () => [{ stop }] };
  const getUserMedia = vi.fn(async () => stream);
  const instances: Recorder[] = [];
  class Recorder {
    mimeType = "audio/webm";
    state = "inactive";
    onstop?: () => void;
    ondataavailable?: (event: { data: Blob }) => void;
    start() {
      instances.push(this);
      this.state = "recording";
    }
    stop() {
      this.state = "inactive";
      this.ondataavailable?.({ data: new Blob(["声音"]) });
      this.onstop?.();
    }
  }
  vi.stubGlobal("MediaRecorder", Recorder);
  vi.stubGlobal("navigator", Object.create(navigator, { mediaDevices: { value: { getUserMedia } } }));
  return { instances, getUserMedia, stop, stream };
}

describe("录音与转写", () => {
  it("授权请求可取消，迟到的麦克风会被释放", async () => {
    const mic = installRecorder();
    const permission = deferred<typeof mic.stream>();
    mic.getUserMedia.mockReturnValueOnce(permission.promise);
    const view = mount({ asr_provider: "dashscope" });
    await start();
    fireEvent.click(screen.getByRole("button", { name: "取消请求" }));
    expect(view.onActive).toHaveBeenLastCalledWith(false);
    await act(async () => permission.resolve(mic.stream));
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(mic.instances).toHaveLength(0);
    expect(view.request).not.toHaveBeenCalled();
  });

  it("取消上传会中止请求，服务端迟到的响应不能改写草稿", async () => {
    const mic = installRecorder();
    const upload = deferred<Response>();
    const view = mount({ asr_provider: "dashscope" }, upload.promise);
    await start();
    fireEvent.click(await screen.findByRole("button", { name: /结束录音/ }));
    await waitFor(() => expect(view.request).toHaveBeenCalledOnce());
    expect(mic.stop).toHaveBeenCalledOnce();
    const signal = view.request.mock.calls[0][1].signal;
    expect(signal?.aborted).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "取消识别" }));
    expect(signal?.aborted).toBe(true);
    await act(async () => upload.resolve(Response.json({ data: { text: "迟到的回答" } })));
    expect(view.setDraft).not.toHaveBeenCalled();
    expect(view.submit).not.toHaveBeenCalled();
    expect(view.onActive).toHaveBeenLastCalledWith(false);
  });

  it.each(["离开", "中断"])("%s时释放麦克风并丢弃未确认的录音", async (action) => {
    const mic = installRecorder();
    const view = mount({ asr_provider: "dashscope" });
    await start();
    await screen.findByRole("button", { name: /结束录音/ });
    await act(async () => {
      if (action === "离开") view.unmount();
      else mic.instances[0].stop();
    });
    expect(mic.stop).toHaveBeenCalledOnce();
    expect(view.request).not.toHaveBeenCalled();
    expect(view.onActive).toHaveBeenLastCalledWith(false);
  });
});

describe("朗读中断", () => {
  it("停止时中断请求，迟到响应不启动音频或浏览器朗读", async () => {
    const pending = deferred<Response>();
    const speak = vi.fn();
    vi.stubGlobal("speechSynthesis", { speak });
    vi.stubGlobal("SpeechSynthesisUtterance", class {});
    const create = vi.fn();
    vi.stubGlobal("URL", class extends URL { static createObjectURL = create; });
    const view = mount({ tts_provider: "edge_tts" }, pending.promise);
    await screen.findByText("浏览器识别");
    fireEvent.click(screen.getByRole("button", { name: "朗读题目" }));
    fireEvent.click(screen.getByRole("button", { name: "停止朗读" }));
    expect(view.request.mock.calls[0][1].signal?.aborted).toBe(true);
    await act(async () => pending.resolve(new Response("音频")));
    expect(create).not.toHaveBeenCalled();
    expect(speak).not.toHaveBeenCalled();
  });

  it("开口作答会停止当前音频并释放地址", async () => {
    installRecognition();
    const pause = vi.fn();
    const play = vi.fn(async () => {});
    const revoke = vi.fn();
    vi.stubGlobal("Audio", class { pause = pause; play = play; });
    vi.stubGlobal("URL", class extends URL {
      static createObjectURL = () => "blob:question";
      static revokeObjectURL = revoke;
    });
    mount({ tts_provider: "edge_tts" }, Promise.resolve(new Response("音频")));
    await screen.findByText("浏览器识别");
    fireEvent.click(screen.getByRole("button", { name: "朗读题目" }));
    await waitFor(() => expect(play).toHaveBeenCalledOnce());
    await start();
    expect(pause).toHaveBeenCalledOnce();
    expect(revoke).toHaveBeenCalledExactlyOnceWith("blob:question");
  });
});
