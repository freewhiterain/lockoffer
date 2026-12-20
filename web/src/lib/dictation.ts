import { apiBaseUrl, type InterviewPromptTarget } from "./api";
import { getAccessToken } from "./auth";

type Options = {
  signal: AbortSignal;
  autoVad: boolean;
  silenceMs: number;
  prepareReadAloud?: boolean;
  onListening: (finish: () => void) => void;
  onFinishing: () => void;
  onPreview: (text: string) => void;
  onLevel: (level: number) => void;
};

type Frame = { pcm: ArrayBuffer; rms: number };
type Transcript = { text: string; warning?: string };
type Phase = "opening" | "listening" | "flushing" | "draining" | "waiting" | "closed";

const bytesPerMs = 16000 * 2 / 1000;
const limitMs = 180000;
const connectMs = 15000;
// The API allows two seconds of jitter. Reserve one second for the network.
const burstBytes = 1000 * bytesPerMs;
const loginError = "登录状态已失效，请刷新页面后再试。";
const networkError = "实时听写连接中断，请检查网络后重试。";
const micError = "无法采集声音，请检查麦克风及浏览器权限。";

function endpoint({ sessionId, turnId }: InterviewPromptTarget) {
  const path = "/interviews/sessions/" + encodeURIComponent(sessionId)
    + "/turns/" + encodeURIComponent(turnId) + "/dictation";
  const url = new URL(apiBaseUrl() + path, window.location.href);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  return url.href;
}

class Microphone {
  private context = new AudioContext();
  private stream?: MediaStream;
  private processor?: AudioWorkletNode;
  private source?: MediaStreamAudioSourceNode;
  private closed = false;

  constructor(private fail: () => void) {}

  async prepare() {
    const { context } = this;
    await Promise.all([
      context.resume(),
      context.audioWorklet.addModule("/dictation-worklet.js"),
      navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 } }).then((stream) => {
        // The permission prompt may outlive cancellation or a failed module load.
        if (this.closed) {
          stream.getTracks().forEach((track) => track.stop());
          return;
        }
        this.stream = stream;
        for (const track of stream.getAudioTracks()) track.addEventListener("ended", this.fail);
      }),
    ]);
    if (this.closed) return;
    if (context.state !== "running") throw new Error();
    if (!this.stream?.getAudioTracks().some((track) => track.readyState === "live")) throw new Error();
    this.source = context.createMediaStreamSource(this.stream);
    this.processor = new AudioWorkletNode(context, "dictation", {
      numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit",
    });
    this.processor.onprocessorerror = this.fail;
  }

  listen(onFrame: (frame: Frame | null) => void) {
    if (!this.processor || !this.source || this.context.state !== "running") throw new Error();
    this.processor.port.onmessage = ({ data }) => onFrame(data);
    // Cascaded biquads form a 4th-order Butterworth low-pass before resampling.
    // Web Audio's low-pass Q uses decibels.
    let input: AudioNode = this.source;
    if (this.context.sampleRate > 16000) {
      for (const q of [0.5412, 1.3066]) {
        const filter = this.context.createBiquadFilter();
        filter.type = "lowpass";
        filter.frequency.value = 6800;
        filter.Q.value = 20 * Math.log10(q);
        input = input.connect(filter);
      }
    }
    input.connect(this.processor);
  }

  flush() {
    this.processor?.port.postMessage("flush");
  }

  close() {
    if (this.closed) return;
    this.closed = true;
    this.source?.disconnect();
    if (this.processor) {
      this.processor.onprocessorerror = null;
      this.processor.port.onmessage = null;
      this.processor.port.close();
    }
    this.stream?.getTracks().forEach((track) => {
      track.removeEventListener("ended", this.fail);
      track.stop();
    });
    void this.context.close().catch(() => {});
  }
}

function silenceDetector({ autoVad, silenceMs, onLevel }: Options) {
  let spoke = false;
  let quietMs = 0;
  return ({ rms, pcm }: Frame) => {
    onLevel(Math.min(1, rms * 8));
    if (!autoVad) return false;
    if (rms > 0.024) spoke = true;
    quietMs = spoke && rms < 0.013 ? quietMs + pcm.byteLength / bytesPerMs : 0;
    return quietMs >= silenceMs;
  };
}

class Dictation {
  private phase: Phase = "opening";
  private confirmed = "";
  private captured = 0;
  private limited = false;
  private timer?: ReturnType<typeof setTimeout>;
  private connectTimer?: ReturnType<typeof setTimeout>;
  private sendTimer?: ReturnType<typeof setTimeout>;
  private ready = false;
  private pending: ArrayBuffer[] = [];
  private pendingBytes = 0;
  private credit = burstBytes;
  private lastDrain = 0;
  private socket?: WebSocket;
  private readonly mic = new Microphone(() => this.interrupt(micError));
  private readonly silent: ReturnType<typeof silenceDetector>;

  constructor(
    private readonly options: Options,
    private readonly complete: (result: Transcript) => void,
  ) {
    this.silent = silenceDetector(options);
  }

  private interrupt(message: string) {
    if (this.phase === "closed") return;
    this.close();
    const notice = this.confirmed.trim() ? " 仅保留已确认的文字，请核对后手动提交。" : "";
    this.complete({ text: this.confirmed, warning: message + notice });
  }

  private offline = () => this.interrupt(networkError);

  private deadline(ms: number, action: () => void) {
    clearTimeout(this.timer);
    this.timer = setTimeout(action, ms);
  }

  async open(target: InterviewPromptTarget, token: string) {
    window.addEventListener("offline", this.offline);
    this.deadline(30000, () => this.interrupt("等待麦克风授权超时。"));
    try {
      await this.mic.prepare();
    } catch {
      return this.interrupt(micError);
    }
    if (this.options.signal.aborted || this.phase === "closed") return;
    // Start local capture as soon as permission and the worklet are ready.
    // No PCM leaves the browser until authorization and provider readiness.
    try {
      this.mic.listen((frame) => this.audio(frame));
    } catch {
      return this.interrupt(micError);
    }
    try {
      this.socket = new WebSocket(endpoint(target));
    } catch {
      return this.offline();
    }
    this.socket.onopen = () => this.send(JSON.stringify({
      access_token: token, expected_followup_index: target.step,
    }));
    this.socket.onmessage = ({ data }) => this.receive(data);
    this.socket.onerror = this.offline;
    this.socket.onclose = ({ code }) => this.interrupt(code === 4401 ? loginError : networkError);
    this.phase = "listening";
    this.connectTimer = setTimeout(() => this.interrupt("连接听写服务超时。"), connectMs);
    this.deadline(limitMs, () => this.finish(true));
    this.options.onListening(() => this.finish());
  }

  close() {
    if (this.phase === "closed") return;
    this.phase = "closed";
    clearTimeout(this.timer);
    clearTimeout(this.connectTimer);
    clearTimeout(this.sendTimer);
    this.pending.length = 0;
    this.pendingBytes = 0;
    window.removeEventListener("offline", this.offline);
    this.mic.close();
    const { socket } = this;
    if (socket) {
      socket.onmessage = socket.onopen = socket.onerror = socket.onclose = null;
      socket.close();
    }
  }

  private finish(atLimit = false) {
    // The last frame can reach the limit while a manual stop is flushing.
    if (atLimit) this.limited = true;
    if (this.phase !== "listening") return;
    this.phase = "flushing";
    this.options.onFinishing();
    this.deadline(2000, () => this.interrupt(micError));
    this.mic.flush();
  }

  private send(data: string | ArrayBuffer) {
    if (this.phase === "closed") return false;
    const { socket } = this;
    if (socket?.readyState !== WebSocket.OPEN || socket.bufferedAmount > 2000 * bytesPerMs) {
      this.offline();
      return false;
    }
    try {
      socket.send(data);
      return true;
    } catch {
      this.offline();
      return false;
    }
  }

  // Send a short opening burst, then pace any backlog at the sample rate.
  // The same queue handles a delayed ready, a busy main thread and the tail.
  private drain() {
    if (!this.ready || this.sendTimer !== undefined || this.phase === "closed") return;
    const now = performance.now();
    this.credit = Math.min(burstBytes, this.credit + (now - this.lastDrain) * bytesPerMs);
    this.lastDrain = now;
    while (this.pending.length) {
      const pcm = this.pending[0];
      if (pcm.byteLength > this.credit) {
        this.sendTimer = setTimeout(() => {
          this.sendTimer = undefined;
          this.drain();
        }, Math.ceil((pcm.byteLength - this.credit) / bytesPerMs));
        return;
      }
      if (!this.send(pcm)) return;
      this.pending.shift();
      this.pendingBytes -= pcm.byteLength;
      this.credit -= pcm.byteLength;
    }
    if (this.phase === "draining") {
      this.phase = "waiting";
      this.deadline(15000, () => this.interrupt("等待听写定稿超时。"));
      this.send(JSON.stringify(this.options.prepareReadAloud && !this.limited
        ? { event: "finish", prepare_read_aloud: true }
        : { event: "finish" }));
    }
  }

  private audio(frame: Frame | null) {
    if (this.phase !== "listening" && this.phase !== "flushing") return;
    // The worklet sends null only after the final, possibly short frame.
    if (frame === null) {
      if (this.phase !== "flushing") return this.interrupt(micError);
      this.mic.close();
      if (!this.captured) return this.interrupt("没有录到声音，请重试。");
      this.phase = "draining";
      this.deadline(connectMs + 2000, this.offline);
      return this.drain();
    }
    const remaining = limitMs * bytesPerMs - this.captured;
    const truncated = frame.pcm.byteLength > remaining;
    const pcm = truncated ? frame.pcm.slice(0, remaining) : frame.pcm;
    if (!pcm.byteLength) return;
    if (this.pendingBytes + pcm.byteLength > connectMs * bytesPerMs)
      return this.interrupt("听写连接过慢，请检查网络后重新录音。");
    this.pending.push(pcm);
    this.pendingBytes += pcm.byteLength;
    this.captured += pcm.byteLength;
    this.drain();
    if (this.captured === limitMs * bytesPerMs) this.finish(true);
    else if (this.phase === "listening" && this.silent(frame)) this.finish();
  }

  private receive(data: string) {
    if (this.phase === "closed") return;
    let update;
    try {
      update = JSON.parse(data);
    } catch {
      return this.interrupt("听写结果格式有误。");
    }
    if (update?.event === "error") {
      const detail = typeof update.message === "string" && update.message.trim();
      return this.interrupt(detail || networkError);
    }
    if (!this.ready && update?.event === "ready") {
      this.ready = true;
      clearTimeout(this.connectTimer);
      return this.drain();
    }
    if (!this.ready || typeof update?.text !== "string" || typeof update.confirmed !== "string")
      return this.interrupt("收到无效的听写结果。");
    if (update.event === "preview") {
      this.confirmed = update.confirmed;
      this.options.onPreview(update.text);
    } else if (this.phase === "waiting" && update.event === "final" && update.text === update.confirmed) {
      this.confirmed = update.text;
      if (this.limited) this.interrupt("已达到 3 分钟录音上限。");
      else this.complete({ text: this.confirmed });
    } else this.interrupt("听写未能完整定稿。");
  }
}

// One connection yields at most one draft. Only a matching final after our finish
// is safe for the caller's optional auto-submit.
export async function startDictation(target: InterviewPromptTarget, options: Options): Promise<Transcript> {
  const { signal } = options;
  signal.throwIfAborted();
  const token = getAccessToken();
  if (!token) throw new Error(loginError);
  if (!navigator.mediaDevices?.getUserMedia || typeof AudioContext === "undefined"
    || typeof AudioWorkletNode === "undefined" || typeof WebSocket === "undefined")
    throw new Error("当前环境不支持实时听写，请使用支持麦克风的安全连接，或改用文字作答。");

  let session: Dictation | undefined;
  let abort: (() => void) | undefined;
  try {
    return await new Promise<Transcript>((resolve, reject) => {
      session = new Dictation(options, resolve);
      abort = () => {
        session?.close();
        reject(signal.reason);
      };
      signal.addEventListener("abort", abort);
      void session.open(target, token).catch(reject);
    });
  } finally {
    if (abort) signal.removeEventListener("abort", abort);
    session?.close();
  }
}
