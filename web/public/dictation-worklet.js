// The Web Audio graph supplies filtered mono samples at the device rate.
// Keep fractional time across render quanta, including 44.1 kHz microphones.
class DictationProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.phase = 0;
    this.previous = 0;
    this.frame = new DataView(new ArrayBuffer(3200));
    this.used = 0;
    this.energy = 0;
    this.finished = false;
    this.port.onmessage = ({ data }) => {
      if (data !== "flush" || this.finished) return;
      this.finished = true;
      if (this.used) this.emitFrame();
      this.port.postMessage(null);
    };
  }

  emitFrame() {
    const pcm = this.frame.buffer.slice(0, this.used);
    const rms = Math.sqrt(this.energy / (this.used / 2));
    this.port.postMessage({ pcm, rms }, [pcm]);
    this.used = 0;
    this.energy = 0;
  }

  process(inputs) {
    if (this.finished) return false;
    const mono = inputs[0]?.[0];
    if (!mono) return true;
    for (const sample of mono) {
      this.phase += 16000;
      while (this.phase >= sampleRate) {
        this.phase -= sampleRate;
        const value = sample + (this.previous - sample) * (this.phase / 16000);
        const pcm = Math.max(-32768, Math.min(32767, Math.round(value * 32768)));
        this.frame.setInt16(this.used, pcm, true);
        this.used += 2;
        this.energy += value * value;
        if (this.used === this.frame.byteLength) this.emitFrame();
      }
      this.previous = sample;
    }
    return true;
  }
}

registerProcessor("dictation", DictationProcessor);
