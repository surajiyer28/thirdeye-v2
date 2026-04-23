/**
 * useCaptureStream — client-side live capture for Go Live.
 *
 * Owns three things:
 *   1. A getUserMedia MediaStream (camera + mic) via useWebCamera.
 *   2. A MediaRecorder that emits one self-contained audio blob every
 *      ~10 s via useMediaRecorder, which we forward to /ws/capture as
 *      `audio_chunk` messages.
 *   3. A requestAnimationFrame-driven frame grabber that snapshots the
 *      video track to a canvas every ~3 s, encodes it as a JPEG, and
 *      forwards it as a `video_frame` message.
 *
 * The backend's /ws/capture handler fans out both arms (W4 = memory,
 * W5 = monitoring). See backend/services/capture/capture_ws.py and
 * backend/services/capture/capture_session_manager.py.
 *
 * Web-only in this iteration. Native (Expo) will need a separate
 * implementation based on expo-camera + expo-audio that funnels into the
 * same WSClient.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { Platform } from "react-native";

import { WSClient } from "../lib/websocket";

import { useMediaRecorder } from "./useMediaRecorder";
import { useWebCamera } from "./useWebCamera";

// ---------------------------------------------------------------------------
// Tuning knobs — line up with docs/functional_plan.md §2.
// ---------------------------------------------------------------------------
const VIDEO_FRAME_INTERVAL_MS = 3_000;
const AUDIO_CHUNK_INTERVAL_MS = 10_000;
const VIDEO_FRAME_JPEG_QUALITY = 0.7;
const VIDEO_FRAME_MAX_WIDTH = 960;

// ---------------------------------------------------------------------------
// Blob → base64 (data URL minus "data:*/*;base64,") — browser-native.
// ---------------------------------------------------------------------------
function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onloadend = () => {
      const result = reader.result;
      if (typeof result !== "string") {
        reject(new Error("blob → base64 returned non-string"));
        return;
      }
      const comma = result.indexOf(",");
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.onerror = () => reject(reader.error ?? new Error("blob read error"));
    reader.readAsDataURL(blob);
  });
}

export interface UseCaptureStreamOpts {
  /** Source ID to tag every capture message with. Required. */
  sourceId: string | null;
  /**
   * When true, the hook proactively opens the /ws/capture socket and
   * starts pushing frames/audio. Toggle false to stop. The hook keeps
   * the MediaStream alive between toggles.
   */
  enabled: boolean;
}

export interface CaptureStreamState {
  isStreaming: boolean;
  isConnected: boolean;
  framesSent: number;
  audioChunksSent: number;
  error: string | null;
  /** The live camera MediaStream — expose so callers can render a preview. */
  mediaStream: MediaStream | null;
}

export function useCaptureStream({
  sourceId,
  enabled,
}: UseCaptureStreamOpts): CaptureStreamState & {
  /** Force a clean teardown (stops camera + ws + recorder). */
  stop: () => void;
} {
  const [isConnected, setIsConnected] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [framesSent, setFramesSent] = useState(0);
  const [audioChunksSent, setAudioChunksSent] = useState(0);
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WSClient | null>(null);
  const captureReadyRef = useRef(false);
  const frameLoopRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const videoElRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  const { stream, start: startCamera, stop: stopCamera } = useWebCamera({
    video: true,
    audio: true,
  });

  // -------------------------------------------------------------------------
  // Audio recorder — on each chunk, read blob → base64 → ws.send.
  // -------------------------------------------------------------------------
  const handleAudioChunk = useCallback(
    async (blob: Blob, _idx: number, mimeType: string) => {
      const ws = wsRef.current;
      if (!ws || !ws.isOpen() || !captureReadyRef.current || !sourceId) return;
      try {
        const b64 = await blobToBase64(blob);
        ws.send({
          type: "audio_chunk",
          source_id: sourceId,
          data: b64,
          mime: mimeType || "audio/webm",
          duration_ms: AUDIO_CHUNK_INTERVAL_MS,
          ts: new Date().toISOString(),
        });
        setAudioChunksSent((n) => n + 1);
      } catch (e) {
        console.error("[useCaptureStream] audio encode failed:", e);
      }
    },
    [sourceId]
  );

  const { start: startRecorder, stop: stopRecorder } = useMediaRecorder({
    kind: "audio",
    chunkIntervalMs: AUDIO_CHUNK_INTERVAL_MS,
    onChunk: handleAudioChunk,
  });

  // -------------------------------------------------------------------------
  // Video frame grabber — setInterval + hidden canvas.
  // -------------------------------------------------------------------------
  const ensureVideoEl = useCallback((mediaStream: MediaStream) => {
    if (Platform.OS !== "web") return null;
    if (videoElRef.current) {
      videoElRef.current.srcObject = mediaStream;
      return videoElRef.current;
    }
    const el = document.createElement("video");
    el.autoplay = true;
    el.muted = true;
    el.playsInline = true;
    el.srcObject = mediaStream;
    // Do not attach to DOM — it just needs to decode frames we can draw.
    el.play().catch(() => {
      // Autoplay failure will surface as missing frames; the caller can
      // still show the real preview via LocalCameraPreview.
    });
    videoElRef.current = el;
    return el;
  }, []);

  const ensureCanvas = useCallback(() => {
    if (canvasRef.current) return canvasRef.current;
    if (Platform.OS !== "web") return null;
    canvasRef.current = document.createElement("canvas");
    return canvasRef.current;
  }, []);

  const grabAndSendFrame = useCallback(async () => {
    const ws = wsRef.current;
    if (!ws || !ws.isOpen() || !captureReadyRef.current || !sourceId) return;
    const video = videoElRef.current;
    const canvas = ensureCanvas();
    if (!video || !canvas) return;
    if (!video.videoWidth || !video.videoHeight) return;

    const scale = Math.min(1, VIDEO_FRAME_MAX_WIDTH / video.videoWidth);
    const w = Math.round(video.videoWidth * scale);
    const h = Math.round(video.videoHeight * scale);
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.drawImage(video, 0, 0, w, h);

    const dataUrl = canvas.toDataURL("image/jpeg", VIDEO_FRAME_JPEG_QUALITY);
    const comma = dataUrl.indexOf(",");
    const b64 = comma >= 0 ? dataUrl.slice(comma + 1) : dataUrl;
    ws.send({
      type: "video_frame",
      source_id: sourceId,
      data: b64,
      ts: new Date().toISOString(),
    });
    setFramesSent((n) => n + 1);
  }, [ensureCanvas, sourceId]);

  // -------------------------------------------------------------------------
  // Start / stop orchestration
  // -------------------------------------------------------------------------
  const stop = useCallback(() => {
    setIsStreaming(false);
    captureReadyRef.current = false;

    if (frameLoopRef.current) {
      clearInterval(frameLoopRef.current);
      frameLoopRef.current = null;
    }
    try {
      stopRecorder();
    } catch {
      // ignore
    }
    const ws = wsRef.current;
    if (ws) {
      try {
        if (ws.isOpen()) {
          ws.send({ type: "session_stop" });
        }
      } catch {
        // ignore
      }
      ws.disconnect();
    }
    wsRef.current = null;
    setIsConnected(false);

    if (videoElRef.current) {
      try {
        videoElRef.current.pause();
      } catch {
        // ignore
      }
      videoElRef.current.srcObject = null;
      videoElRef.current = null;
    }
    stopCamera();
  }, [stopCamera, stopRecorder]);

  useEffect(() => {
    if (Platform.OS !== "web") {
      // Native path will be added later (expo-camera + expo-audio).
      return;
    }
    if (!enabled || !sourceId) {
      return;
    }

    let cancelled = false;

    (async () => {
      setError(null);
      const mediaStream = stream ?? (await startCamera());
      if (!mediaStream || cancelled) {
        if (!mediaStream) setError("Could not access camera + microphone");
        return;
      }

      ensureVideoEl(mediaStream);

      const client = new WSClient(
        "capture",
        {
          onOpen: () => {
            setIsConnected(true);
            client.send({ type: "session_start", source_id: sourceId });
          },
          onMessage: (msg) => {
            if (msg.type === "capture_ready") {
              captureReadyRef.current = true;
              setIsStreaming(true);

              // Kick off audio chunking and periodic frame grab.
              // MediaRecorder is configured for audio/webm — hand it an
              // audio-only stream, otherwise Chromium throws
              // "Failed to execute 'start' on 'MediaRecorder'" when the
              // mimeType doesn't match the stream's video track. Video
              // frames are still sourced from the full mediaStream via
              // the canvas grabber below.
              const audioOnly = new MediaStream(mediaStream.getAudioTracks());
              startRecorder(audioOnly);

              if (frameLoopRef.current) {
                clearInterval(frameLoopRef.current);
              }
              frameLoopRef.current = setInterval(() => {
                void grabAndSendFrame();
              }, VIDEO_FRAME_INTERVAL_MS);
            }
            if (msg.type === "error") {
              const m =
                typeof msg.message === "string" ? msg.message : "capture error";
              setError(m);
            }
          },
          onClose: () => {
            setIsConnected(false);
            captureReadyRef.current = false;
          },
          onError: () => setError("Capture socket error"),
        },
        { disableReconnect: true }
      );
      wsRef.current = client;
      void client.connect();
    })();

    return () => {
      cancelled = true;
      stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enabled, sourceId]);

  return {
    isStreaming,
    isConnected,
    framesSent,
    audioChunksSent,
    error,
    mediaStream: stream,
    stop,
  };
}
