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
import { WSClient } from "../lib/websocket";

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

  const feedRef = useRef<WSClient | null>(null);
  const liveRef = useRef<WSClient | null>(null);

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
   * Start the live session.
   *
   * 1. Fetch the user's registered sources (if `sourceIds` not passed in).
   * 2. Call POST /api/v1/sources/{id}/start for each source so the backend
   *    spins up a camera worker per source. Errors per source are logged but
   *    do not abort the overall start.
   * 3. Open the /ws/feed WebSocket so we start receiving frames + analysis.
   * 4. Open the /ws/live WebSocket (text-mode fallback — see note above).
   */
  const startSession = useCallback(
    async (sourceIds?: string[]) => {
      setError(null);
      try {
        let ids = sourceIds;
        if (!ids) {
          const sources = await api.listSources();
          ids = sources.map((s) => s.id);
        }

        // Step (a): start every camera worker on the backend.
        await Promise.allSettled(ids.map((id) => api.startSource(id)));

        // Step (b): open /ws/feed to start receiving frames/analysis.
        openFeed();

        // Open /ws/live alongside so switch_on/switch_off/text_query plumbing
        // is ready — Gemini Live itself is deferred and will stay in fallback
        // text mode on the server.
        openLive();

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
    [openFeed, openLive]
  );

  /**
   * Stop the live session: tear down both sockets and ask the backend to stop
   * each camera worker. Failures in the stop calls are logged but do not
   * throw.
   */
  const stopSession = useCallback(async () => {
    closeFeed();
    closeLive();

    const ids = sessionState.sourceIds;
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

  return {
    frames,
    narrations,
    sessionState,
    error,
    startSession,
    stopSession,
    toggleConversation,
    sendTextQuery,
  };
}
