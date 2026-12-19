// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest";
import { clearAuthSession, saveAuthSession } from "@/lib/auth";
import { playQuestionAudio } from "@/lib/questionAudio";

const target = { sessionId: "session", turnId: "question", step: 2 };
const headers = { "Content-Type": "audio/pcm; rate=24000" };
const silence = (ms: number) => new Uint8Array(ms * 48);

class Source {
  buffer!: { samples: Float32Array; sampleRate: number };
  onended: (() => void) | null = null;
  start = vi.fn((_when: number) => {});
  stop = vi.fn();
  connect = vi.fn();
  disconnect = vi.fn();
}

function playback() {
  const sources: Source[] = [];
  const audio = {
    state: "running",
    currentTime: 0,
    destination: {},
    createBuffer(channels: number, length: number, sampleRate: number) {
      expect(channels).toBe(1);
      const samples = new Float32Array(length);
      return { samples, sampleRate, getChannelData: () => samples };
    },
    createBufferSource() {
      const source = new Source();
      sources.push(source);
      return source;
    },
    resume: vi.fn(async () => {}),
    close: vi.fn(async () => {}),
  };
  vi.stubGlobal("AudioContext", class {
    constructor() { return audio; }
  });
  const fetch = vi.fn<(_url: string, _init: RequestInit) => Promise<Response>>();
  vi.stubGlobal("fetch", fetch);
  const controller = new AbortController();
  return { audio, sources, fetch, controller, start: () => playQuestionAudio(target, controller.signal) };
}

function responseStream() {
  let writer!: ReadableStreamDefaultController<Uint8Array>;
  const cancel = vi.fn();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) { writer = controller; },
    cancel,
  });
  return { writer, response: new Response(stream, { headers }), cancel };
}

afterEach(() => {
  clearAuthSession();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("按当前题目流式朗读", () => {
  it.each([true, false])("只有显式开启千问听写时才请求预连接 %s", async (enabled) => {
    const { fetch, controller } = playback();
    fetch.mockReturnValue(new Promise(() => {}));
    const result = playQuestionAudio(target, controller.signal, enabled);
    expect(JSON.parse(String(fetch.mock.calls[0][1].body))).toEqual({
      expected_followup_index: 2,
      ...(enabled && { prepare_dictation: true }),
    });
    controller.abort();
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
  });

  it("续签后只上传题号与追问序号，正确拼接跨块的有符号小端采样，实际播完才结束", async () => {
    saveAuthSession({
      access_token: "old",
      refresh_token: "refresh",
      user: { id: "me", email: "test@example.com", name: "用户" },
    });
    const { start, sources, fetch, audio } = playback();
    const { writer, response } = responseStream();
    fetch
      .mockResolvedValueOnce(Response.json({}, { status: 401 }))
      .mockResolvedValueOnce(Response.json({ data: { access_token: "new", refresh_token: "next" } }))
      .mockResolvedValueOnce(response);
    const finished = vi.fn();
    const result = start().then(finished);
    writer.enqueue(Uint8Array.of(0));
    writer.enqueue(Uint8Array.of(128, 255, 127, 0));
    writer.enqueue(Uint8Array.of(64));
    writer.enqueue(silence(200));
    await vi.waitFor(() => expect(sources.length).toBeGreaterThan(0));
    expect(fetch).toHaveBeenCalledTimes(3);
    const [url, request] = fetch.mock.calls[2];
    expect(url).toBe("/api/v1/interviews/sessions/session/turns/question/read-aloud");
    expect(request.method).toBe("POST");
    expect(JSON.parse(String(request.body))).toEqual({ expected_followup_index: 2 });
    expect(new Headers(request.headers).get("Authorization")).toBe("Bearer new");
    expect([...sources[0].buffer.samples.slice(0, 3)]).toEqual([-1, 32767 / 32768, 0.5]);
    writer.enqueue(Uint8Array.of(0, 192));
    writer.close();
    await vi.waitFor(() => expect(sources.at(-1)?.buffer.samples.at(-1)).toBe(-0.5));
    expect(sources.reduce((sum, source) => sum + source.buffer.samples.length, 0)).toBe(4804);
    let scheduled = sources[0].start.mock.calls[0][0];
    for (const source of sources) {
      expect(source.buffer.sampleRate).toBe(24000);
      expect(source.start.mock.calls[0][0]).toBeCloseTo(scheduled);
      scheduled += source.buffer.samples.length / 24000;
    }
    sources.slice(0, -1).forEach((source) => source.onended?.());
    expect(finished).not.toHaveBeenCalled();
    expect(audio.close).not.toHaveBeenCalled();
    sources.at(-1)?.onended?.();
    await result;
    expect(audio.close).toHaveBeenCalledOnce();
    expect(response.body?.locked).toBe(false);
    for (const source of sources) expect(source.disconnect).toHaveBeenCalledOnce();
  });

  it.each(["接收中", "缓冲已排队"])("%s打断，取消网络和所有待播节点", async (phase) => {
    const { start, controller, sources, fetch, audio } = playback();
    const { writer, response, cancel } = responseStream();
    fetch.mockResolvedValue(response);
    writer.enqueue(silence(400));
    if (phase === "缓冲已排队") writer.close();
    const result = start();
    await vi.waitFor(() => expect(sources.length).toBeGreaterThan(1));
    controller.abort();
    expect(fetch.mock.calls[0][1].signal?.aborted).toBe(true);
    if (phase === "接收中") expect(cancel).toHaveBeenCalledOnce();
    for (const source of sources) {
      expect(source.stop).toHaveBeenCalledOnce();
      expect(source.disconnect).toHaveBeenCalledOnce();
    }
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    expect(response.body?.locked).toBe(false);
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it("取消正在解锁的声卡后，即使恢复也不再请求合成", async () => {
    const { start, audio, fetch, controller } = playback();
    audio.state = "suspended";
    let unlock!: () => void;
    audio.resume.mockReturnValue(new Promise((resolve) => { unlock = resolve; }));
    const result = start();
    controller.abort();
    audio.state = "running";
    unlock();
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    expect(fetch).not.toHaveBeenCalled();
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it("浏览器未解锁时不请求合成，避免等待权限一直不返回", async () => {
    vi.useFakeTimers();
    const { start, audio, fetch } = playback();
    audio.state = "suspended";
    audio.resume.mockReturnValue(new Promise(() => {}));
    const result = expect(start()).rejects.toThrow(/点击/);
    await vi.advanceTimersByTimeAsync(3000);
    await result;
    expect(fetch).not.toHaveBeenCalled();
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it("停止后不等迟到的响应，也不会重启播放", async () => {
    const { start, fetch, sources, audio, controller } = playback();
    let reply!: (response: Response) => void;
    fetch.mockReturnValue(new Promise((resolve) => { reply = resolve; }));
    const result = start();
    controller.abort();
    expect(fetch.mock.calls[0][1].signal?.aborted).toBe(true);
    await expect(result).rejects.toMatchObject({ name: "AbortError" });
    const { response, writer, cancel } = responseStream();
    writer.enqueue(silence(400));
    reply(response);
    await vi.waitFor(() => expect(cancel).toHaveBeenCalledOnce());
    expect(response.body?.locked).toBe(false);
    expect(sources).toHaveLength(0);
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it("题目过期时保留冲突提示，不改用另一种语音服务", async () => {
    const { start, fetch, sources, audio } = playback();
    fetch.mockResolvedValue(Response.json({ message: "题目已更新" }, { status: 409 }));
    await expect(start()).rejects.toMatchObject({ status: 409, message: "题目已更新" });
    expect(fetch).toHaveBeenCalledOnce();
    expect(sources).toHaveLength(0);
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it("音频收到后播放设备无响应，超时清空队列", async () => {
    vi.useFakeTimers();
    const { start, fetch, sources, audio } = playback();
    fetch.mockResolvedValue(new Response(silence(100), { headers }));
    const result = expect(start()).rejects.toThrow(/播放中断/);
    await vi.advanceTimersByTimeAsync(6000);
    await result;
    expect(sources[0].stop).toHaveBeenCalledOnce();
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it("异常断流立即停止已排队的声音，且不重试", async () => {
    const { start, fetch, sources, audio } = playback();
    const { writer, response } = responseStream();
    fetch.mockResolvedValue(response);
    writer.enqueue(silence(200));
    const result = start();
    await vi.waitFor(() => expect(sources.length).toBeGreaterThan(0));
    writer.error(new TypeError("network error"));
    await expect(result).rejects.toThrow(/中断/);
    expect(sources[0].stop).toHaveBeenCalledOnce();
    expect(fetch).toHaveBeenCalledOnce();
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it("服务端中途失去响应时释放请求", async () => {
    vi.useFakeTimers();
    const { start, fetch, audio } = playback();
    const { response, cancel } = responseStream();
    fetch.mockResolvedValue(response);
    const result = expect(start()).rejects.toThrow(/超时|中断/);
    await vi.advanceTimersByTimeAsync(30000);
    await result;
    expect(cancel).toHaveBeenCalledOnce();
    expect(audio.close).toHaveBeenCalledOnce();
  });

  it.each([
    ["错误格式", () => Response.json({})],
    ["空响应", () => new Response(silence(0), { headers })],
    ["半个采样", () => new Response(Uint8Array.of(1, 2, 3), { headers })],
    ["过长音频", () => new Response(silence(180_001), { headers })],
  ] as const)("%s会终止播放", async (_, response) => {
    const { start, fetch, audio, sources } = playback();
    fetch.mockResolvedValue(response());
    await expect(start()).rejects.toThrow(/音频/);
    expect(sources).toHaveLength(0);
    expect(audio.close).toHaveBeenCalledOnce();
  });
});
