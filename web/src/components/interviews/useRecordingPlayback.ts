import { useCallback, useEffect, useRef, useState } from "react";
import { apiBlobRequest } from "@/lib/api";

export type RecordingSegment = {
  id: number;
  start_seconds?: number | null;
  end_seconds?: number | null;
};
export type Playback = {
  id: number;
  phase: "loading" | "playing" | "paused" | "failed";
  error?: string;
  end?: number;
};

export function segmentTimes({ start_seconds: start, end_seconds: end }: RecordingSegment) {
  if (start == null || end == null || !Number.isFinite(end) || start < 0 || !(end > start))
    return undefined;
  return { start, end };
}

type RecordingRequest = { controller: AbortController; data: Promise<Blob> };

export function useRecordingPlayback(path: string) {
  const audio = useRef<HTMLAudioElement>(null);
  const recording = useRef<RecordingRequest | null>(null);
  const url = useRef<string | null>(null);
  const sequence = useRef(0);
  const [status, renderStatus] = useState<Playback>();
  const active = useRef<Playback | undefined>(undefined);
  const setStatus = useCallback((next?: Playback) => {
    active.current = next;
    renderStatus(next);
  }, []);

  useEffect(() => {
    const player = audio.current;
    setStatus(undefined);
    return () => {
      sequence.current++;
      recording.current?.controller.abort();
      recording.current = null;
      if (url.current) {
        player?.pause();
        player?.removeAttribute("src");
        player?.load();
        URL.revokeObjectURL(url.current);
        url.current = null;
      }
    };
  }, [path, setStatus]);

  const stop = useCallback(() => {
    sequence.current++;
    if (url.current) audio.current?.pause();
    setStatus(undefined);
  }, [setStatus]);

  const toggle = useCallback(async (segment: RecordingSegment) => {
    const player = audio.current;
    if (!player) return;
    const { id } = segment;
    const attempt = ++sequence.current;
    const status = active.current;
    const same = id === status?.id;
    if (same && status.phase === "playing") {
      player.pause();
      setStatus({ id, phase: "paused" });
      return;
    }

    if (url.current) player.pause();
    const range = segmentTimes(segment);
    setStatus({ id, phase: "loading" });
    // A switch during download shares the request. Only the last selection can play.
    try {
      if (!recording.current) {
        const controller = new AbortController();
        recording.current = {
          controller,
          data: apiBlobRequest(path + "/recording", { signal: controller.signal }),
        };
      }
      const blob = await recording.current.data;
      if (attempt !== sequence.current) return;
      if (!blob.size) throw new Error("empty recording");
      if (!url.current) {
        url.current = URL.createObjectURL(blob);
        player.src = url.current;
      }
      if (!same || status.phase !== "paused") player.currentTime = range?.start ?? 0;
      await player.play();
      if (attempt !== sequence.current) return;
      if (range && range.start >= player.duration) {
        player.pause();
        setStatus({ id, phase: "failed", error: "此段超出了录音时长，请直接核对文字。" });
        return;
      }
      setStatus({ id, phase: "playing", end: range?.end });
    } catch (error) {
      if (attempt !== sequence.current) return;
      if (error instanceof DOMException && error.name === "NotAllowedError") {
        setStatus({ id, phase: "paused", error: "浏览器已暂停播放，请点继续。" });
        return;
      }
      if (url.current) {
        URL.revokeObjectURL(url.current);
        url.current = null;
      }
      recording.current = null;
      setStatus({ id, phase: "failed", error: "原录音无法播放，请重试或直接核对文字。" });
    }
  }, [path, setStatus]);

  useEffect(() => {
    const player = audio.current;
    if (!player || status?.phase !== "playing") return;
    const end = status.end;
    let timer: number | undefined;
    function checkTime() {
      if (!player || end == null || active.current !== status) return;
      window.clearTimeout(timer);
      const remaining = end - player.currentTime;
      if (remaining <= 0) stop();
      else timer = window.setTimeout(checkTime, Math.max(20, remaining * 1000));
    }
    player.addEventListener("timeupdate", checkTime);
    player.addEventListener("ended", stop);
    checkTime();
    return () => {
      window.clearTimeout(timer);
      player.removeEventListener("timeupdate", checkTime);
      player.removeEventListener("ended", stop);
    };
  }, [status, stop]);

  return { audio, status, toggle, stop };
}
