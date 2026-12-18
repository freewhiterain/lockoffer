// @vitest-environment jsdom
import React from "react";
import "@testing-library/jest-dom/vitest";
import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import VoiceAnswer from "@/components/interviews/VoiceAnswer";
import type { SpeechSettings } from "@/lib/types";

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((done) => { resolve = done; });
  return { promise, resolve };
}

function mount(settings: Partial<SpeechSettings> = {}, response?: Promise<Response>) {
  const config = { asr_provider: "browser", tts_provider: "browser", auto_vad: true, ...settings };
  const request = vi.fn((_path: string, _options: RequestInit) => response);
  vi.stubGlobal("fetch", (path: string, options: RequestInit) =>
    path.endsWith("/settings/speech")
      ? Promise.resolve(Response.json({ data: config }))
      : request(path, options),
  );
  const props = {
    question: "你负责什么？",
    preferences: { autoRead: false, autoSubmit: true },
    busy: false,
    draft: "先说明背景",
    submit: vi.fn(),
    setDraft: vi.fn(),
    onActive: vi.fn(),
    updatePreferences: vi.fn(),
  };
  return { ...props, request, ...render(<VoiceAnswer {...props} />) };
}

async function start() {
  await screen.findByText(/浏览器识别|语音服务转写/);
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

  it("识别错误或主动取消后，旧回调不影响下一次录音", async () => {
    const sessions = installRecognition();
    const view = mount();
    await start();
    await act(async () => {
      sessions[0].result("意外中断");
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
