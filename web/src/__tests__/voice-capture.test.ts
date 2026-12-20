import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SpeechSettings } from "@/lib/types";
import { captureVoice } from "@/lib/voiceCapture";

beforeEach(() => {
  vi.useFakeTimers();
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

function install(autoVad = true) {
  class Recognition {
    continuous = false;
    onstart?: () => void;
    onspeechstart?: () => void;
    onspeechend?: () => void;
    onresult?: (event: object) => void;
    onend?: () => void;
    start() {
      instances.push(this);
      this.onstart?.();
    }
    stop = vi.fn();
    abort = vi.fn();
    result(sentences: string[], interim = "") {
      const results = sentences.map((transcript) => ({ isFinal: true, 0: { transcript } }));
      if (interim) results.push({ isFinal: false, 0: { transcript: interim } });
      this.onresult?.({ results });
    }
  }
  const instances: Recognition[] = [];
  const getUserMedia = vi.fn();
  vi.stubGlobal("window", { SpeechRecognition: Recognition, MediaRecorder: class {} });
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
  const controller = new AbortController();
  const callbacks = {
    signal: controller.signal, autoVad,
    onListening: vi.fn(), onFinishing: vi.fn(), onLevel: vi.fn(), onPreview: vi.fn(),
  };
  const run = (asr_provider: SpeechSettings["asr_provider"] = "browser") => captureVoice(
    { asr_provider, vad_silence_ms: 950 } as SpeechSettings,
    { sessionId: "session", turnId: "turn", step: 0 },
    callbacks,
  );
  return { run, instances, getUserMedia, controller, callbacks };
}

describe("浏览器连续作答", () => {
  it("遵循停顿设置，短停后再次开口就取消计时，多句只结束一次", async () => {
    const { run, instances, callbacks, getUserMedia } = install();
    const result = run();
    const speech = instances[0];
    expect(speech.continuous).toBe(true);
    speech.onspeechend?.();
    vi.advanceTimersByTime(2000);
    speech.result(["先说背景。"]);
    speech.onspeechend?.();
    vi.advanceTimersByTime(949);
    speech.onspeechstart?.();
    vi.advanceTimersByTime(1000);
    speech.result(["先说背景。"], "再说");
    vi.advanceTimersByTime(1000);
    expect(callbacks.onPreview).toHaveBeenLastCalledWith("先说背景。再说");
    speech.result(["先说背景。", "再说结果。"]);
    vi.advanceTimersByTime(949);
    expect(speech.stop).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    callbacks.onListening.mock.calls[0][0]();
    expect(callbacks.onFinishing).toHaveBeenCalledOnce();
    expect(speech.stop).toHaveBeenCalledOnce();
    speech.onend?.();
    await expect(result).resolves.toEqual({ text: "先说背景。再说结果。" });
    expect(getUserMedia).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("再次开口后前句才定稿，直到本句结束才计算停顿", async () => {
    const { run, instances, callbacks } = install();
    const result = run();
    const speech = instances[0];
    speech.onspeechstart?.();
    speech.result([], "第一句");
    speech.onspeechend?.();
    vi.advanceTimersByTime(400);
    speech.onspeechstart?.();
    speech.result(["第一句。"]);
    vi.advanceTimersByTime(1200);
    expect(speech.stop).not.toHaveBeenCalled();
    expect(callbacks.onFinishing).not.toHaveBeenCalled();
    speech.result(["第一句。"], "第二");
    speech.result(["第一句。", "第二句。"]);
    speech.onspeechend?.();
    vi.advanceTimersByTime(950);
    expect(speech.stop).toHaveBeenCalledOnce();
    speech.onend?.();
    await expect(result).resolves.toEqual({ text: "第一句。第二句。" });
  });

  it("停顿后重复的临时字幕不会取消或重置静音计时", async () => {
    const { run, instances } = install();
    const result = run();
    const speech = instances[0];
    speech.onspeechstart?.();
    speech.result([], "第一句");
    speech.onspeechend?.();
    vi.advanceTimersByTime(700);
    speech.result([], "第一句");
    vi.advanceTimersByTime(250);
    expect(speech.stop).toHaveBeenCalledOnce();
    speech.onend?.();
    await expect(result).resolves.toEqual({ text: "", warning: expect.stringMatching(/未能定稿/) });
  });

  it("识别器只报告 speechstart 时仍可根据定稿自动结束", async () => {
    const { run, instances } = install();
    const result = run();
    const speech = instances[0];
    speech.onspeechstart?.();
    speech.result([], "第一");
    speech.result(["第一句。"]);
    vi.advanceTimersByTime(950);
    expect(speech.stop).toHaveBeenCalledOnce();
    speech.onend?.();
    await expect(result).resolves.toEqual({ text: "第一句。" });
  });

  it("没有 speechstart 时临时字幕也会打断静音计时，手动停止无需等待", async () => {
    const { run, instances, callbacks } = install();
    const result = run();
    const speech = instances[0];
    speech.result(["第一句。"]);
    vi.advanceTimersByTime(900);
    speech.result(["第一句。"], "第");
    vi.advanceTimersByTime(2000);
    expect(speech.stop).not.toHaveBeenCalled();
    callbacks.onListening.mock.calls[0][0]();
    expect(speech.stop).toHaveBeenCalledOnce();
    speech.result(["第一句。", "第二句。"]);
    speech.onend?.();
    await expect(result).resolves.toEqual({ text: "第一句。第二句。" });
    expect(vi.getTimerCount()).toBe(0);
  });

  it("停顿后的字幕定稿不重复等待整段静音", async () => {
    const { run, instances } = install();
    const result = run();
    const speech = instances[0];
    speech.result([], "完整");
    speech.onspeechend?.();
    vi.advanceTimersByTime(700);
    speech.result(["完整回答"]);
    vi.advanceTimersByTime(250);
    expect(speech.stop).toHaveBeenCalledOnce();
    speech.onend?.();
    await expect(result).resolves.toEqual({ text: "完整回答" });
  });

  it.each([true, false])("浏览器自行停止不会触发自动提交，自动停顿 %s", async (autoVad) => {
    const { run, instances } = install(autoVad);
    const result = run();
    const speech = instances[0];
    speech.result(["说到一半。"]);
    speech.onspeechend?.();
    vi.advanceTimersByTime(autoVad ? 900 : 10000);
    expect(speech.stop).not.toHaveBeenCalled();
    speech.onend?.();
    await expect(result).resolves.toEqual({ text: "说到一半。", warning: expect.stringMatching(/手动提交/) });
    expect(vi.getTimerCount()).toBe(0);
  });

  it("停止后浏览器一直未结束时，释放识别器并只保留已确认的文字", async () => {
    const { run, instances } = install();
    const result = run();
    const speech = instances[0];
    speech.result(["已确认"], "不完整");
    speech.onspeechend?.();
    vi.advanceTimersByTime(950);
    expect(speech.stop).toHaveBeenCalledOnce();
    vi.advanceTimersByTime(5000);
    await expect(result).resolves.toEqual({ text: "已确认", warning: expect.stringMatching(/手动提交/) });
    expect(speech.abort).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("静音计时中取消不会再次停止或发布结果", async () => {
    const { run, instances, controller, callbacks } = install();
    const result = run();
    const speech = instances[0];
    speech.result(["第一句。"]);
    controller.abort();
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    expect(vi.getTimerCount()).toBe(0);
    expect(speech.abort).toHaveBeenCalledOnce();
    expect(callbacks.onFinishing).not.toHaveBeenCalled();
  });

  it("已取消的请求不启动识别器，也不申请麦克风", async () => {
    const { run, instances, controller, getUserMedia } = install();
    controller.abort();
    await expect(run()).rejects.toMatchObject({ name: "AbortError" });
    await expect(run("dashscope")).rejects.toMatchObject({ name: "AbortError" });
    expect(instances).toHaveLength(0);
    expect(getUserMedia).not.toHaveBeenCalled();
  });
});
