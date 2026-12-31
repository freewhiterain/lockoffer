import { expect, it } from "vitest";
import { monoPcm } from "@/lib/trialVoice";

function audio(samples: number[], sampleRate = 16000) {
  return {
    sampleRate,
    length: samples.length,
    getChannelData: () => Float32Array.from(samples),
  };
}

it("encodes little-endian signed PCM with a known sample count and clips both peaks", () => {
  const bytes = monoPcm(audio([-1.1, 0, 1.2, 0.5]));
  expect([...new Uint8Array(bytes)]).toEqual([0, 128, 0, 0, 255, 127, 0, 64]);
});

it("rejects empty, oversize or incorrectly sampled recordings", () => {
  expect(() => monoPcm(audio([]))).toThrow();
  expect(() => monoPcm(audio([1], 48000))).toThrow();
  expect(() => monoPcm(audio(new Array(120 * 16000 + 1)))).toThrow();
});
