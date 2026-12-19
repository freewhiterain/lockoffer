import { ApiError, apiStreamRequest, type InterviewPromptTarget } from "./api";

const SAMPLE_RATE = 24_000;
const MAX_BYTES = 180 * SAMPLE_RATE * 2;
const UNLOCK_MESSAGE = "浏览器已阻止自动朗读，请点击“朗读题目”重试。";

// AudioContext.resume() and playback completion do not accept AbortSignal.
// Release the listener after each operation, including every network read.
async function waitFor<T>(
  operation: Promise<T>,
  signal: AbortSignal,
  timeoutMs: number,
  message = "朗读连接中断或超时，请稍后重试。",
) {
  let dispose!: () => void;
  const interrupt = new Promise<never>((_, reject) => {
    const cancel = () => reject(signal.reason);
    const timer = setTimeout(() => reject(new Error(message)), timeoutMs);
    if (signal.aborted) cancel();
    else signal.addEventListener("abort", cancel, { once: true });
    dispose = () => {
      signal.removeEventListener("abort", cancel);
      clearTimeout(timer);
    };
  });
  try {
    return await Promise.race([operation, interrupt]);
  } catch (error) {
    signal.throwIfAborted();
    if (error instanceof ApiError) throw error;
    throw new Error(message);
  } finally {
    dispose();
  }
}

class PcmQueue {
  // Network chunks may end halfway through a sample. Schedule 80 ms at a
  // time so a fragmented response doesn't create a node per packet.
  private readonly block = new Uint8Array(SAMPLE_RATE * 2 * 0.08);
  private readonly playing = new Map<AudioBufferSourceNode, Promise<void>>();
  private filled = 0;
  private total = 0;
  private nextStart = 0;

  constructor(private readonly context: AudioContext) {}

  push(bytes: Uint8Array) {
    this.total += bytes.length;
    if (this.total > MAX_BYTES) throw new Error("朗读音频过长。");
    for (let offset = 0; offset < bytes.length; ) {
      const count = Math.min(bytes.length - offset, this.block.length - this.filled);
      this.block.set(bytes.subarray(offset, offset + count), this.filled);
      offset += count;
      this.filled += count;
      if (this.filled === this.block.length) this.schedule();
    }
  }

  private schedule() {
    const buffer = this.context.createBuffer(1, this.filled / 2, SAMPLE_RATE);
    const samples = buffer.getChannelData(0);
    const data = new DataView(this.block.buffer);
    for (let i = 0; i < samples.length; i++) samples[i] = data.getInt16(i * 2, true) / 32768;
    this.filled = 0;
    const node = this.context.createBufferSource();
    node.buffer = buffer;
    node.connect(this.context.destination);
    const now = this.context.currentTime;
    if (this.nextStart <= now) this.nextStart = now + 0.04;
    node.start(this.nextStart);
    this.nextStart += samples.length / SAMPLE_RATE;
    const ended = new Promise<void>((resolve) => {
      node.onended = () => {
        node.disconnect();
        this.playing.delete(node);
        resolve();
      };
    });
    this.playing.set(node, ended);
  }

  async drain(signal: AbortSignal) {
    if (this.total === 0 || this.total % 2) throw new Error("朗读音频缺失或不完整。");
    if (this.filled) this.schedule();
    const remainingMs = Math.max(0, this.nextStart - this.context.currentTime) * 1000;
    await waitFor(Promise.all(this.playing.values()), signal, remainingMs + 5000, "音频播放中断。");
  }

  stop() {
    for (const node of this.playing.keys()) {
      node.onended = null;
      node.stop();
      node.disconnect();
    }
    this.playing.clear();
  }
}

export async function playQuestionAudio(
  { sessionId, turnId, step }: InterviewPromptTarget,
  signal: AbortSignal,
  prepareDictation = false,
): Promise<void> {
  signal.throwIfAborted();
  if (!window.AudioContext) throw new Error("当前设备不支持流式朗读。");
  const context = new window.AudioContext();
  const queue = new PcmQueue(context);
  const request = new AbortController();
  let pending: Promise<Response> | undefined;
  let reader: ReadableStreamDefaultReader<Uint8Array> | undefined;
  const stop = () => {
    if (request.signal.aborted) return;
    queue.stop();
    request.abort();
    // A response can still win the race with abort. Dispose of its body even
    // when we have already moved on to recording or reading another prompt.
    if (reader) void reader.cancel().catch(() => {});
    else void pending?.then((response) => response.body?.cancel()).catch(() => {});
  };
  signal.addEventListener("abort", stop, { once: true });
  try {
    // Unlock on the original user gesture, before requesting paid audio.
    if (context.state !== "running") await waitFor(context.resume(), signal, 2000, UNLOCK_MESSAGE);
    signal.throwIfAborted();
    if (context.state !== "running") throw new Error(UNLOCK_MESSAGE);
    const path = "/interviews/sessions/" + encodeURIComponent(sessionId)
      + "/turns/" + encodeURIComponent(turnId) + "/read-aloud";
    pending = apiStreamRequest(path, {
      method: "POST",
      headers: { Accept: "audio/pcm" },
      body: JSON.stringify({
        expected_followup_index: step,
        ...(prepareDictation === true && { prepare_dictation: true }),
      }),
      signal: request.signal,
    });
    const response = await waitFor(pending, signal, 20_000);
    signal.throwIfAborted();
    const format = response.headers.get("Content-Type")?.split(";")[0].trim().toLowerCase();
    if (!response.body || format !== "audio/pcm") throw new Error("朗读音频格式不受支持。");
    reader = response.body.getReader();
    while (true) {
      const { done, value } = await waitFor(reader.read(), signal, 15_000);
      signal.throwIfAborted();
      if (done) break;
      queue.push(value);
    }
    await queue.drain(signal);
    signal.throwIfAborted();
  } catch (error) {
    stop();
    throw error;
  } finally {
    signal.removeEventListener("abort", stop);
    reader?.releaseLock();
    void context.close().catch(() => {});
  }
}
