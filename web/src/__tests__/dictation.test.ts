import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { startDictation } from "@/lib/dictation";

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "/api/v1");
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

function install() {
  const track = Object.assign(new EventTarget(), { stop: vi.fn(), readyState: "live" });
  const stream = { getTracks: () => [track], getAudioTracks: () => [track] };
  const getUserMedia = vi.fn(async () => stream);
  const port = {
    close: vi.fn(), postMessage: vi.fn(),
    onmessage: null as null | ((event: { data: unknown }) => void),
  };
  const close = vi.fn(async () => {});
  const connect = vi.fn((node: unknown) => node);
  const source = { connect, disconnect: vi.fn() };
  const addModule = vi.fn(async () => {});
  class Context {
    sampleRate = 48000;
    state = "running";
    audioWorklet = { addModule };
    resume = async () => {};
    createMediaStreamSource = () => source;
    createBiquadFilter = () => ({ connect: (to: unknown) => to, frequency: {}, Q: {} });
    close = close;
  }
  const connections: Socket[] = [];
  class Socket {
    static OPEN = 1;
    readyState = 0;
    bufferedAmount = 0;
    onopen?: () => void;
    onmessage?: (event: { data: string }) => void;
    onclose?: (event: { code: number }) => void;
    send = vi.fn();
    close = vi.fn();
    constructor(readonly url: string) { connections.push(this); }
    open() { this.readyState = 1; this.onopen?.(); }
    receive(data: object) { this.onmessage?.({ data: JSON.stringify(data) }); }
  }
  const session = {
    user: { id: "me", email: "me@example.com" }, access_token: "private", refresh_token: "secret",
  };
  vi.stubGlobal("window", Object.assign(new EventTarget(), {
    location: new URL("https://practice.example.com/interviews/example"),
    sessionStorage: { getItem: () => JSON.stringify(session) },
    AudioContext: Context,
  }));
  vi.stubGlobal("navigator", { mediaDevices: { getUserMedia } });
  vi.stubGlobal("AudioContext", Context);
  vi.stubGlobal("AudioWorkletNode", class { port = port; disconnect = vi.fn(); });
  vi.stubGlobal("WebSocket", Socket);

  const controller = new AbortController();
  const callbacks = {
    signal: controller.signal, autoVad: false, silenceMs: 200,
    onLevel: vi.fn(), onListening: vi.fn(), onFinishing: vi.fn(), onPreview: vi.fn(),
  };
  const run = () => startDictation({ sessionId: "s", turnId: "t", step: 2 }, callbacks);
  const frame = (rms: number, size = 3200) =>
    port.onmessage?.({ data: { pcm: new ArrayBuffer(size), rms } });
  const flushed = () => port.onmessage?.({ data: null });
  async function listen() {
    const result = run();
    await vi.advanceTimersByTimeAsync(0);
    const socket = connections[0];
    socket.open();
    socket.receive({ event: "ready" });
    return { socket, result, finish: callbacks.onListening.mock.calls[0][0] as () => void };
  }
  return { track, stream, getUserMedia, connections, controller, callbacks, run, close, port, connect,
    frame, flushed, listen, addModule };
}

describe("千问实时听写", () => {
  it("认证令牌只发在首帧，收到 ready 才启动麦克风传输，结束前发完尾帧", async () => {
    const mic = install();
    const result = mic.run();
    await vi.advanceTimersByTimeAsync(0);
    const socket = mic.connections[0];
    expect(String(socket.url)).toBe("wss://practice.example.com/api/v1/interviews/sessions/s/turns/t/dictation");
    expect(mic.addModule).toHaveBeenCalledWith("/dictation-worklet.js");
    socket.open();
    expect(mic.connect).not.toHaveBeenCalled();
    expect(mic.callbacks.onListening).not.toHaveBeenCalled();
    expect(JSON.parse(socket.send.mock.calls[0][0])).toEqual({ access_token: "private", expected_followup_index: 2 });
    socket.receive({ event: "ready" });
    mic.frame(0.4);
    socket.receive({ event: "preview", text: "第一句。还", confirmed: "第一句。" });
    expect(mic.callbacks.onPreview).toHaveBeenCalledWith("第一句。还");
    expect(mic.callbacks.onLevel).toHaveBeenCalledWith(1);
    const finish = mic.callbacks.onListening.mock.calls[0][0];
    finish();
    finish();
    expect(mic.callbacks.onFinishing).toHaveBeenCalledOnce();
    expect(mic.port.postMessage).toHaveBeenCalledExactlyOnceWith("flush");
    expect(socket.send).toHaveBeenCalledTimes(2);
    mic.frame(0, 12);
    mic.flushed();
    expect(socket.send.mock.calls.map(([frame]) => frame.byteLength ?? JSON.parse(frame).event)).toEqual([
      undefined, 3200, 12, "finish",
    ]);
    expect(mic.track.stop).toHaveBeenCalledOnce();
    socket.receive({ event: "final", text: "第一句。第二句。", confirmed: "第一句。第二句。" });
    await expect(result).resolves.toEqual({ text: "第一句。第二句。" });
    expect(socket.close).toHaveBeenCalledOnce();
    expect(mic.close).toHaveBeenCalledOnce();
    expect(vi.getTimerCount()).toBe(0);
  });

  it("未开口的静音不触发，开口后按音频时长检测停顿", async () => {
    const mic = install();
    mic.callbacks.autoVad = true;
    const { socket, result } = await mic.listen();
    mic.frame(0);
    mic.frame(0);
    mic.frame(0.08);
    mic.frame(0);
    expect(mic.callbacks.onFinishing).not.toHaveBeenCalled();
    mic.frame(0);
    expect(mic.callbacks.onFinishing).toHaveBeenCalledOnce();
    mic.flushed();
    socket.receive({ event: "final", text: "回答", confirmed: "回答" });
    await expect(result).resolves.toEqual({ text: "回答" });
  });

  it.each(["断线", "超时", "提前定稿", "未定稿", "设备中断", "服务失败", "网络拥堵", "格式错误"])(
    "%s时仅恢复已确认文字并阻止自动提交", async (reason) => {
      const mic = install();
      const { socket, result, finish } = await mic.listen();
      mic.frame(0.07);
      socket.receive({ event: "preview", confirmed: "完整", text: "完整，未定" });
      if (reason === "断线") socket.onclose?.({ code: 1006 });
      if (reason === "超时") {
        finish();
        mic.flushed();
        await vi.advanceTimersByTimeAsync(30000);
      }
      if (reason === "提前定稿") socket.receive({ event: "final", confirmed: "过早", text: "过早" });
      if (reason === "未定稿") {
        finish();
        mic.flushed();
        socket.receive({ event: "final", confirmed: "完整", text: "完整，未定" });
      }
      if (reason === "设备中断") mic.track.dispatchEvent(new Event("ended"));
      if (reason === "服务失败") socket.receive({ event: "error", message: "服务失败" });
      if (reason === "网络拥堵") {
        socket.bufferedAmount = 1024 * 1024;
        mic.frame(0.2);
      }
      if (reason === "格式错误") socket.onmessage?.({ data: "{" });
      await expect(result).resolves.toEqual({ text: "完整", warning: expect.stringMatching(/核对/) });
      expect(mic.track.stop).toHaveBeenCalledOnce();
      expect(socket.close).toHaveBeenCalledOnce();
    },
  );

  it("主动取消后丢弃确认文字和延迟字幕，停止网络与采集", async () => {
    const mic = install();
    const { result, socket, finish } = await mic.listen();
    socket.receive({ event: "preview", text: "旧稿", confirmed: "旧稿" });
    const stale = socket.onmessage;
    mic.controller.abort();
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    stale?.({ data: JSON.stringify({ event: "preview", text: "迟到", confirmed: "迟到" }) });
    finish();
    expect(mic.callbacks.onPreview).toHaveBeenCalledOnce();
    expect(mic.callbacks.onFinishing).not.toHaveBeenCalled();
    expect(socket.close).toHaveBeenCalledOnce();
    expect(mic.track.stop).toHaveBeenCalledOnce();
  });

  it("授权迟到时释放麦克风，不连接服务端", async () => {
    const mic = install();
    let grant!: (stream: typeof mic.stream) => void;
    mic.getUserMedia.mockReturnValue(new Promise((resolve) => { grant = resolve; }));
    const result = mic.run();
    mic.controller.abort();
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    grant(mic.stream);
    await vi.advanceTimersByTimeAsync(0);
    expect(mic.track.stop).toHaveBeenCalledOnce();
    expect(mic.close).toHaveBeenCalledOnce();
    expect(mic.connections).toHaveLength(0);
  });

  it("初始化错误时不打开云端连接", async () => {
    const mic = install();
    mic.addModule.mockRejectedValueOnce(new Error("worklet unavailable"));
    await expect(mic.run()).resolves.toMatchObject({ text: "", warning: expect.stringContaining("麦克风") });
    expect(mic.track.stop).toHaveBeenCalledOnce();
    expect(mic.close).toHaveBeenCalledOnce();
    expect(mic.connections).toHaveLength(0);
  });

  it("到达三分钟时截断积压帧，需核对后手动提交", async () => {
    const mic = install();
    const { result, socket } = await mic.listen();
    for (let i = 0; i < 1802; i++) mic.frame(0.1);
    expect(mic.callbacks.onFinishing).toHaveBeenCalledOnce();
    mic.flushed();
    expect(socket.send).toHaveBeenCalledTimes(1802);
    socket.receive({ event: "final", text: "已录", confirmed: "已录" });
    await expect(result).resolves.toEqual({ text: "已录", warning: expect.stringMatching(/上限.*核对/) });
  });

  it.each(["登录失效", "连接超时", "无音频"])("%s时不发多余的请求", async (reason) => {
    const mic = install();
    const result = mic.run();
    await vi.advanceTimersByTimeAsync(0);
    const socket = mic.connections[0];
    socket.open();
    if (reason === "登录失效") socket.onclose?.({ code: 4401 });
    if (reason === "连接超时") await vi.advanceTimersByTimeAsync(30000);
    if (reason === "无音频") {
      socket.receive({ event: "ready" });
      mic.callbacks.onListening.mock.calls[0][0]();
      mic.flushed();
    }
    await expect(result).resolves.toMatchObject({ text: "", warning: expect.stringMatching(/登录|超时|声音/) });
    expect(socket.send).toHaveBeenCalledOnce();
    expect(mic.connections).toHaveLength(1);
    expect(mic.track.stop).toHaveBeenCalledOnce();
  });
});

type Processor = {
  process: (inputs: Float32Array[][]) => boolean;
  port: { onmessage: (e: { data: string }) => void };
};

// Execute the exact static asset delivered by Next, with a stubbed worklet host.
function worklet(sampleRate: number) {
  const frames: ({ pcm: ArrayBuffer; rms: number } | null)[] = [];
  let processor!: Processor;
  runInNewContext(readFileSync("public/dictation-worklet.js", "utf8"), {
    sampleRate,
    AudioWorkletProcessor: class {
      port = { postMessage: (frame: typeof frames[number]) => frames.push(frame) };
    },
    registerProcessor: (name: string, Registered: new () => Processor) => {
      expect(name).toBe("dictation");
      processor = new Registered();
    },
  });
  return { frames, processor };
}

describe("音频工作线程", () => {
  it.each([16000, 44100, 48000])("%i Hz 每 100 毫秒输出 3200 字节，尾帧只送一次", (rate) => {
    const { frames, processor } = worklet(rate);
    const input = new Float32Array(rate * 1.25).fill(0.5);
    for (let start = 0; start < input.length; start += 128)
      processor.process([[input.subarray(start, start + 128)]]);
    expect(frames).toHaveLength(12);
    for (const frame of frames) {
      expect(frame?.pcm.byteLength).toBe(3200);
      expect(frame?.rms).toBeCloseTo(0.5);
    }
    processor.port.onmessage({ data: "flush" });
    processor.port.onmessage({ data: "flush" });
    expect(processor.process([[input]])).toBe(false);
    expect(frames).toHaveLength(14);
    expect(frames[12]?.pcm.byteLength).toBe(1600);
    expect(frames[13]).toBeNull();
  });

  it("饱和裁剪，输出小端有符号 16 位 PCM", () => {
    const { frames, processor } = worklet(16000);
    processor.process([[Float32Array.of(1.2, -1.2, 0.5, -0.5)]]);
    processor.port.onmessage({ data: "flush" });
    expect(Array.from(new Uint8Array(frames[0]!.pcm))).toEqual([255, 127, 0, 128, 0, 64, 0, 192]);
  });
});
