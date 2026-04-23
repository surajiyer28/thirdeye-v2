/**
 * useMediaRecorder — web MediaRecorder wrapper that emits self-contained
 * chunks on an interval.
 *
 * Ported from `recall-ai/mobile/hooks/useMediaRecorder.ts` — behaviour kept
 * verbatim. Why cycle stop/start every `chunkIntervalMs` instead of using
 * MediaRecorder's built-in timeslice? Each cycle produces a fully-decodable
 * blob (webm container with its own header), so the backend can treat each
 * one as a standalone file to hand to Whisper — no reassembly needed.
 *
 * Native (iOS/Android) is a no-op — the capture pipeline in V2 runs on web
 * first. Native recording can be added later via `expo-audio`.
 */
import { useCallback, useRef, useState } from "react";
import { Platform } from "react-native";

function pickMimeType(kind: "audio" | "video"): string {
  if (Platform.OS !== "web") return "";
  // Some Windows/Chromium builds expose `MediaRecorder` but not
  // `isTypeSupported` — fall back to browser default in that case.
  if (
    typeof MediaRecorder === "undefined" ||
    typeof MediaRecorder.isTypeSupported !== "function"
  ) {
    return "";
  }
  const candidates =
    kind === "audio"
      ? ["audio/webm;codecs=opus", "audio/webm"]
      : [
          "video/webm;codecs=vp9,opus",
          "video/webm;codecs=vp8,opus",
          "video/webm",
          "video/mp4",
        ];
  for (const mime of candidates) {
    if (MediaRecorder.isTypeSupported(mime)) return mime;
  }
  return "";
}

export interface UseMediaRecorderOpts {
  kind: "audio" | "video";
  chunkIntervalMs?: number;
  onChunk: (blob: Blob, index: number, mimeType: string) => void;
}

export function useMediaRecorder({
  kind,
  chunkIntervalMs = 10_000,
  onChunk,
}: UseMediaRecorderOpts) {
  const [isRecording, setIsRecording] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [chunkCount, setChunkCount] = useState(0);

  const recorderRef = useRef<MediaRecorder | null>(null);
  const intervalRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const chunkIndexRef = useRef(0);
  const streamRef = useRef<MediaStream | null>(null);
  const mimeRef = useRef<string>("");

  const start = useCallback(
    (stream: MediaStream) => {
      if (Platform.OS !== "web") return;
      streamRef.current = stream;
      const mimeType = pickMimeType(kind);
      mimeRef.current = mimeType;

      const startRecorder = () => {
        const opts: MediaRecorderOptions = {};
        if (mimeType) opts.mimeType = mimeType;
        let recorder: MediaRecorder;
        try {
          recorder = new MediaRecorder(stream, opts);
        } catch (e) {
          console.error("[useMediaRecorder] MediaRecorder construct failed:", e);
          return;
        }

        recorder.ondataavailable = (e) => {
          if (e.data && e.data.size > 0) {
            const idx = chunkIndexRef.current;
            chunkIndexRef.current += 1;
            setChunkCount(chunkIndexRef.current);
            const effectiveMime =
              (recorder.mimeType && recorder.mimeType.split(";")[0]) || mimeType;
            onChunk(e.data, idx, effectiveMime);
          }
        };

        recorder.start();
        recorderRef.current = recorder;
      };

      startRecorder();
      setIsRecording(true);
      setElapsed(0);
      chunkIndexRef.current = 0;
      setChunkCount(0);

      // Cycle stop/start every chunkIntervalMs so each chunk is a fully-
      // decodable blob rather than a partial tail.
      intervalRef.current = setInterval(() => {
        const prev = recorderRef.current;
        if (prev && prev.state === "recording") {
          prev.stop();
        }
        startRecorder();
      }, chunkIntervalMs);

      const t0 = Date.now();
      timerRef.current = setInterval(() => {
        setElapsed(Math.floor((Date.now() - t0) / 1000));
      }, 1000);
    },
    [kind, chunkIntervalMs, onChunk]
  );

  const stop = useCallback(() => {
    if (intervalRef.current) {
      clearInterval(intervalRef.current);
      intervalRef.current = null;
    }
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    const recorder = recorderRef.current;
    if (recorder && recorder.state === "recording") {
      try {
        recorder.stop();
      } catch {
        // ignore — already stopped
      }
    }
    recorderRef.current = null;
    setIsRecording(false);
  }, []);

  return {
    start,
    stop,
    isRecording,
    elapsed,
    chunkCount,
    mimeType: mimeRef.current,
  };
}
