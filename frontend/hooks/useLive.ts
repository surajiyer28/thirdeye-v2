/**
 * useLive — Go Live session state.
 *
 * Contract (plan §11, Phase 6, step 2):
 *   - `frames`         — Map of source_id → latest frame + analysis
 *   - `narrations`     — running list of scene-analysis strings derived from
 *                        /ws/feed analysis payloads
 *   - `sessionState`   — { isLive, conversationIsLive, sourceIds, startedAt }
 *   - `startSession()` — (a) calls api.startSource(id) for every registered
 *                        source so backend camera workers begin streaming;
 *                        (b) opens /ws/feed to receive frames & analysis.
 *   - `stopSession()`  — closes /ws/feed + /ws/live and calls
 *                        api.stopSource(id) for every source.
 *   - `toggleConversation()` — sends switch_on/switch_off over /ws/live.
 *
 * Important deferred-item note: Gemini Live streaming is not functional on
 * the backend (SDK fallback). `/ws/live` is still connected so the switch_on
 * / switch_off / text_query plumbing is in place, but voice responses will
 * not return in Phase 6. Text chat remains the canonical answer path via
 * useChat + POST /chat.
 */
import { useCallback, useEffect, useRef, useState } from "react";

import * as api from "../lib/api";
import type { Source } from "../lib/types";
import { WSClient } from "../lib/websocket";

import { useCaptureStream } from "./useCaptureStream";

export interface LiveFrame {
  source_id: string;
  frame_b64: string | null;
  analysis: Record<string, unknown> | null;
  timestamp: string;
}

export interface LiveSessionState {
  isLive: boolean;
  conversationIsLive: boolean;
  sourceIds: string[];
  startedAt: string | null;
}

export interface Narration {
  id: string;                    // synthetic unique id for list keys
  sourceId: string;
  text: string;
  timestamp: string;
}

const MAX_NARRATIONS = 40;

// ---------------------------------------------------------------------------
// Analysis → human readable narration
// ---------------------------------------------------------------------------
//
// The backend's /ws/feed payload carries an `analysis` object produced by the
// VisionNode. We surface the most useful single-line summary we can build
// from it; fall back to "Frame received" if nothing stands out.

function buildNarrationText(
  analysis: Record<string, unknown> | null | undefined
): string | null {
  if (!analysis || typeof analysis !== "object") return null;

  const scene =
    typeof analysis["scene_description"] === "string"
      ? (analysis["scene_description"] as string)
      : null;

  const detections = Array.isArray(analysis["detections"])
    ? (analysis["detections"] as Array<Record<string, unknown>>)
    : [];
  const detectedLabels = detections
    .map((d) => (typeof d["label"] === "string" ? (d["label"] as string) : null))
    .filter((v): v is string => Boolean(v));

  const queryMatch =
    analysis["query_match"] === true ||
    analysis["query_match"] === "true";
  const queryConfidence =
    typeof analysis["query_confidence"] === "number"
      ? (analysis["query_confidence"] as number)
      : null;

  if (queryMatch && detectedLabels.length > 0) {
    const conf = queryConfidence != null ? ` (${Math.round(queryConfidence)}%)` : "";
    return `Match — ${detectedLabels.join(", ")}${conf}`;
  }

  if (scene && scene.trim().length > 0) {
    return scene.length > 140 ? `${scene.slice(0, 137)}…` : scene;
  }

  if (detectedLabels.length > 0) {
    return `Detected: ${detectedLabels.slice(0, 4).join(", ")}`;
  }

  return null;
}

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

const PRIMARY_SOURCE_NAME = "This Browser";

export function useLive() {
  const [frames, setFrames] = useState<Map<string, LiveFrame>>(new Map());
  const [narrations, setNarrations] = useState<Narration[]>([]);
  const [sessionState, setSessionState] = useState<LiveSessionState>({
    isLive: false,
    conversationIsLive: false,
    sourceIds: [],
    startedAt: null,
  });
  const [error, setError] = useState<string | null>(null);

  // The single source-id that the browser's own camera/mic streams for.
  // Picked (or created) at startSession time. Null when not live.
  const [captureSourceId, setCaptureSourceId] = useState<string | null>(null);
  const [captureEnabled, setCaptureEnabled] = useState(false);

  const feedRef = useRef<WSClient | null>(null);
  const liveRef = useRef<WSClient | null>(null);

  // Owns getUserMedia + MediaRecorder + /ws/capture.
  const capture = useCaptureStream({
    sourceId: captureSourceId,
    enabled: captureEnabled,
  });

  // Cleanup on unmount — always tear the sockets down, but do NOT auto-stop
  // backend camera workers (they may still be wanted by other clients).
  useEffect(() => {
    return () => {
      feedRef.current?.disconnect();
      feedRef.current = null;
      liveRef.current?.disconnect();
      liveRef.current = null;
    };
  }, []);

  // -------------------------------------------------------------------------
  // /ws/feed — live frames + analysis from the user's camera workers
  // -------------------------------------------------------------------------

  const openFeed = useCallback(() => {
    if (feedRef.current) return;
    const client = new WSClient("feed", {
      onMessage: (msg) => {
        if (msg.type !== "live_feed_update") return;
        const sourceId =
          (msg.camera_id as string | undefined) ??
          (msg.source_id as string | undefined);
        if (!sourceId) return;

        const frameB64 =
          (msg.frame_b64 as string | undefined) ??
          (msg.frame as string | undefined) ??
          null;
        const analysis =
          (msg.analysis as Record<string, unknown> | null | undefined) ?? null;
        const timestamp =
          (msg.timestamp as string | undefined) ?? new Date().toISOString();

        setFrames((prev) => {
          const next = new Map(prev);
          next.set(sourceId, {
            source_id: sourceId,
            frame_b64: frameB64,
            analysis,
            timestamp,
          });
          return next;
        });

        const text = buildNarrationText(analysis);
        if (text) {
          setNarrations((prev) => {
            const entry: Narration = {
              id: `${sourceId}-${timestamp}-${prev.length}`,
              sourceId,
              text,
              timestamp,
            };
            const next = [entry, ...prev];
            return next.slice(0, MAX_NARRATIONS);
          });
        }
      },
      onError: () => setError("Live feed connection error"),
    });
    feedRef.current = client;
    void client.connect();
  }, []);

  const closeFeed = useCallback(() => {
    feedRef.current?.disconnect();
    feedRef.current = null;
  }, []);

  // -------------------------------------------------------------------------
  // /ws/live — Gemini Live bridge (currently text-fallback only)
  // -------------------------------------------------------------------------

  const openLive = useCallback(() => {
    if (liveRef.current) return;
    const client = new WSClient("live", {
      onMessage: (msg) => {
        if (msg.type === "session_state") {
          setSessionState((prev) => ({
            ...prev,
            isLive: Boolean(msg.is_live),
            conversationIsLive: Boolean(msg.conversation_is_live),
            startedAt:
              (msg.started_at as string | null | undefined) ?? prev.startedAt,
          }));
        }
      },
      onError: () => {
        // Gemini Live is known-deferred — surface a soft warning only.
        console.warn(
          "[useLive] /ws/live error — voice responses are disabled in fallback mode"
        );
      },
    });
    liveRef.current = client;
    void client.connect();
  }, []);

  const closeLive = useCallback(() => {
    liveRef.current?.disconnect();
    liveRef.current = null;
  }, []);

  // -------------------------------------------------------------------------
  // Public API
  // -------------------------------------------------------------------------

  /**
   * Pick (or create) the source row that represents the user's own browser.
   * We need one DB-backed source_id so the backend can tag capture sessions,
   * memories, and alerts correctly.  We prefer:
   *   1. an existing phone source (first_person, has_audio + has_video), or
   *   2. an existing "This Browser" source, or
   *   3. a freshly-created phone source named "This Browser".
   */
  const ensureCaptureSource = useCallback(async (): Promise<Source> => {
    const existing = await api.listSources();
    const phone = existing.find(
      (s) =>
        s.source_type === "phone" &&
        s.capabilities?.has_audio &&
        s.capabilities?.has_video
    );
    if (phone) return phone;
    const named = existing.find((s) => s.name === PRIMARY_SOURCE_NAME);
    if (named) return named;
    return api.createSource({
      name: PRIMARY_SOURCE_NAME,
      source_type: "phone",
      stream_url: null,
      capabilities: {
        has_audio: true,
        has_video: true,
        is_mobile: false,
        is_wearable: false,
        pov: "first_person",
        fixed_location: null,
      },
    });
  }, []);

  /**
   * Start the live session.
   *
   *  1. Pick (or create) the browser-capture source row.
   *  2. Open /ws/feed + /ws/live for downstream UI updates.
   *  3. Flip the capture stream on — useCaptureStream handles
   *     getUserMedia + /ws/capture + MediaRecorder + frame grabber.
   *  4. Additionally call POST /sources/{id}/start for any other sources
   *     that have a stream_url (RTSP/webcam) — those run server-side
   *     via camera_service.
   */
  const startSession = useCallback(
    async (sourceIds?: string[]) => {
      setError(null);
      try {
        const captureSource = await ensureCaptureSource();
        setCaptureSourceId(captureSource.id);

        // Build the final list of source_ids that this session is aware of.
        let ids = sourceIds;
        if (!ids) {
          const sources = await api.listSources();
          ids = sources.map((s) => s.id);
        }
        if (!ids.includes(captureSource.id)) {
          ids = [captureSource.id, ...ids];
        }

        // Server-side camera workers — only for sources with a stream_url
        // (RTSP/webcam/ffmpeg). Phone/browser sources are driven by
        // useCaptureStream below, not by camera_service.
        const serverSide = (await api.listSources()).filter(
          (s) => s.stream_url && s.id !== captureSource.id
        );
        await Promise.allSettled(
          serverSide.map((s) => api.startSource(s.id))
        );

        openFeed();
        openLive();

        // Flip the capture stream on — this triggers the useCaptureStream
        // effect that opens /ws/capture, requests getUserMedia, and starts
        // pushing video_frame + audio_chunk messages to the backend.
        setCaptureEnabled(true);

        setSessionState({
          isLive: true,
          conversationIsLive: false,
          sourceIds: ids,
          startedAt: new Date().toISOString(),
        });
      } catch (e: unknown) {
        setError(e instanceof Error ? e.message : "Failed to start live session");
        throw e;
      }
    },
    [ensureCaptureSource, openFeed, openLive]
  );

  /**
   * Stop the live session: turn the capture stream off, close the feed/live
   * sockets, and stop any server-side camera workers we started.
   */
  const stopSession = useCallback(async () => {
    setCaptureEnabled(false);
    setCaptureSourceId(null);

    closeFeed();
    closeLive();

    const ids = sessionState.sourceIds;
    // Best-effort: we may have started server-side workers for RTSP sources.
    await Promise.allSettled(ids.map((id) => api.stopSource(id)));

    setSessionState({
      isLive: false,
      conversationIsLive: false,
      sourceIds: [],
      startedAt: null,
    });
    setFrames(new Map());
  }, [closeFeed, closeLive, sessionState.sourceIds]);

  /** Toggle conversation responses — server message `switch_on` / `switch_off`. */
  const toggleConversation = useCallback(() => {
    setSessionState((prev) => {
      const next = !prev.conversationIsLive;
      const client = liveRef.current;
      if (client && client.isOpen()) {
        client.send({ type: next ? "switch_on" : "switch_off" });
      }
      return { ...prev, conversationIsLive: next };
    });
  }, []);

  /** Send a text query over /ws/live (text-fallback path for voice mode). */
  const sendTextQuery = useCallback((text: string) => {
    const client = liveRef.current;
    if (client && client.isOpen()) {
      client.send({ type: "text_query", text });
    }
  }, []);

  const combinedError = error ?? capture.error;

  return {
    frames,
    narrations,
    sessionState,
    error: combinedError,
    startSession,
    stopSession,
    toggleConversation,
    sendTextQuery,

    // Browser capture status — useful for UI indicators + local preview.
    captureSourceId,
    captureMediaStream: capture.mediaStream,
    captureIsConnected: capture.isConnected,
    captureFramesSent: capture.framesSent,
    captureAudioChunksSent: capture.audioChunksSent,
  };
}
