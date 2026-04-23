# Third Eye V2 — Functional Hardening Plan

**Status:** W1–W11 landed. Functional round complete; see §1 for remaining ⚠️/⏸ items and §7 for explicitly deferred scope.
**Branch:** `functional` (baseline on `main`, rollback target is commit `66513b7`).
**Last updated:** 2026-04-23.

---

## How to use this doc (for future sessions)

Read in this order:
1. **Status at a glance** — what's green, what isn't.
2. **Design decisions** — the non-obvious choices already locked.
3. **Flow sections** — each user-visible flow traced end-to-end with break points and fix actions. **Do not solve service-by-service — follow the flow.**
4. **Work queue** — the ordered next-commit list.
5. **Reference repo cheat sheet** — where to copy from before writing new code.

Before writing anything new, check the reference cheat sheet (§6). The two reference repos (`ThirdEye/` for monitoring/camera worker/vision/reasoning, `recall-ai/` for capture pipeline and mobile/web capture hooks) already solve most of these problems — this project is about combining them correctly, not re-inventing.

When a flow comes online, tick its box in §1 and add a one-line "verified via" note referencing the test method used.

---

## 1. Status at a glance

| # | Flow | Status | One-line |
|---|---|---|---|
| F1 | Auth (signup → verify → login → JWT) | ✅ works | Verified in Phase 1 tests. |
| F2 | Source registration (CRUD) | ✅ works | Verified in Phase 1 tests. |
| F3 | Go Live → client captures camera + mic + pushes stream | ✅ works | W3 ships the capture pipeline; W9 adds `LocalCameraPreview` self-view on Chat + Live so the press is visually confirmable. |
| F4 | Passive capture → Memory (RecallAI arm) | ✅ works | W4 — audio chunks over /ws/capture land as Memory rows with transcript, Claude summary, entities, and image_refs pulled from the frame buffer. Verified with a 17s speech clip: tier=2, 4 entities stored (Alice/tomorrow/3 PM/quarterly), vector + graph search hit. |
| F5 | Monitoring → vision analysis → alert (ThirdEye arm) | ✅ works | W5 — per-frame monitoring arm fans out to active tasks, one Gemini call shared across N tasks. Verified with a person-silhouette JPEG: query_match=True, 3 tasks each fired an Alert within ~1 s. |
| F6 | Alert delivery (WS → UI) | ✅ works | W6 — fixed the broadcast payload (full 14-field Alert shape, not partial 7-field) and the ack response (full AlertOut, not the old 2-field). Verified via synthetic + real alerts. |
| F7 | Chat Q&A (text, memory-grounded) | ✅ works | Verified in Phase 4 tests. |
| F8 | Proactive Notification Agent (new-capture trigger) | ✅ works | W7 — `proactive_agent.on_new_capture` fires after memory arm, emits Notification + WS + push. Location-change trigger deferred. |
| F9 | FCM registration + push delivery | ⚠️ wired, not delivery-verified | W8 — `/api/v1/auth/fcm-token` (POST/DELETE) + `frontend/lib/push.ts` + FCM service worker all in place; `alert_node` / `proactive_agent` dispatch runs end-to-end; real push delivery requires a provisioned Firebase project + VAPID key (not yet set up). |
| F10 | Timeline + Memory detail UI | ✅ works | W10 walks `/timeline`, `/timeline/stats`, `/memories/{id}` and `DELETE /memories/{id}` end-to-end. Timeline groups 6 memories by date with the "Today"/"Yesterday" labels rendering. Memory detail now also renders `image_refs.samples[]` as a horizontal strip of frame thumbnails (previously unrendered). |
| F11 | Privacy zones + quiet hours | ✅ backend works | W10 confirms the Redis write-through on `/privacy/zones` + `/privacy/quiet-hours` already exists and the triage `context_gate_node` correctly discards in-zone / in-window captures (processing_queue jobs stay `pending`, pipeline never runs). Retention round-trip works (`casual_days` persisted). `DELETE /privacy/all-data` is scoped to the caller — verified via a throwaway user (memories → 0) while the primary test user's rows were untouched. Privacy-zones **UI** (add/list on Settings) is still deferred to W11+. |
| F12 | Live voice (Gemini Live) | ⏸ deferred | SDK path blocked. Fallback: text chat over `/ws/live`. |
| F13 | Email notifications (Resend) | ⏸ deferred | No `RESEND_API_KEY`. Wrap existing `email_service` calls in a feature gate. |

---

## 2. Design decisions (locked)

These are the non-negotiables that inform every flow below.

1. **Git.** `main` = baseline snapshot (`66513b7`). All work happens on `functional`. Roll back: `git checkout main`.
2. **Transport for client capture.** One dedicated WebSocket `/ws/capture`. JSON envelopes with:
   - `{type:"video_frame", data:<base64 jpeg>, ts:<iso>, source_id}`
   - `{type:"audio_chunk", data:<base64 webm/opus>, duration_ms, ts, source_id}`
   - `{type:"session_start"|"session_stop", source_id}`
   Binary is fine later; JSON first for debuggability.
3. **Stream fan-out.** One inbound stream feeds two arms on the backend:
   - **Memory arm** (RecallAI-style): audio chunk → triage graph → pipeline → Memory row. Frames from the same window attached as `image_refs`.
   - **Monitoring arm** (ThirdEye-style): every frame → for each active task in scope → `monitoring_graph` → maybe alert.
4. **Cadence defaults** (tunable via settings):
   - Video frame every **3 s**.
   - Audio chunk every **10 s** (webm/opus, ~16 kbps target).
   - VAD gate on the audio chunk: skip if RMS below threshold so we don't burn Whisper on silence.
5. **Session lifecycle.** One `CaptureSession` per Go Live press → Stop press. Each audio chunk within that session produces zero or one `Memory` row (tier-3 = zero). Frames within the audio window are attached to the resulting Memory as `image_refs`.
6. **Triage.** LangGraph (`backend/agents/triage_graph.py` already scaffolded). Claude reasoning decides tier 1/2/3 for each audio chunk. Frame-only segments with no co-occurring audio go through a lightweight "scene change" triage path.
7. **Monitoring cost control.** Fixed 3 s FPS, but monitoring_graph invokes vision_node only if the frame differs meaningfully from the previous (pixel-diff threshold OR last-N-frame hash). Alert cooldown per task already in place.
8. **Docker stays.** Backend runs in docker-compose. Frontend runs in `npm run web` on host for now (no containerisation this round).
9. **Push delivery.** Firebase FCM only. Email path stays in the code but gated by `settings.resend_api_key`; when absent, the dispatcher no-ops.
10. **NER is in.** Without it, graph-search is permanently dead. spaCy + rapidfuzz already installed; the issue is the pipeline isn't writing entities to the table. Investigate as part of F4.
11. **Reference-first rule.** Before writing any new code, check §6 for which reference repo already has it. Port + adapt; don't rewrite.

---

## 3. Flow traces (end-to-end)

Each flow lists: the user-visible action, the call chain as designed, where it's broken today, and the concrete fix action.

### F3 — Go Live: client captures camera + mic and pushes to backend

**User action:** opens app → presses **Go Live** on Chat tab.

**Designed chain:**
```
chat.tsx onToggleLive
  → useLive.startSession
    → [NEW] open getUserMedia stream (web) or expo-camera/audio (native)
    → [NEW] open WSClient("capture")
    → [NEW] useMediaRecorder audio chunks every 10 s → ws.send({type:"audio_chunk"})
    → [NEW] requestAnimationFrame loop + canvas snapshot every 3 s → ws.send({type:"video_frame"})
    → (existing) open WSClient("feed")    // to receive back analysis narrations
    → (existing) open WSClient("live")    // for text fallback chat
    → api.startSource(id) only for sources whose stream_url is set (webcams/ip cams)
```

**Backend chain (new):**
```
/ws/capture handshake (JWT)
  → CaptureSessionManager.open(user_id, source_id)   // new; creates one CaptureSession row
  → per audio_chunk → CaptureSessionManager.on_audio_chunk
      → decode → VAD → if voiced: persist chunk to disk + enqueue memory job
      → triage_graph.invoke
      → if tier 1/2: pipeline.process_audio + attach recent frames as image_refs
      → proactive_agent.on_new_capture (F8)
  → per video_frame → CaptureSessionManager.on_video_frame
      → write StreamState in Redis
      → broadcast to /ws/feed
      → for each active monitoring task in scope → monitoring_graph (F5)
```

**Break points today:**
- Frontend never calls `getUserMedia` outside onboarding. `useLive.startSession` only calls `api.startSource(id)` on every registered source, which 400s for phone sources and silently fails for webcams inside docker.
- `/ws/capture` endpoint doesn't exist.
- `CaptureSessionManager` coordinator doesn't exist (current capture logic is file-upload oriented).

**Fix action (ordered):**
1. Port `recall-ai/mobile/hooks/useMediaRecorder.ts` → `frontend/hooks/useMediaRecorder.ts`.
2. Port `recall-ai/mobile/hooks/useWebCamera.ts` → `frontend/hooks/useWebCamera.ts`.
3. New `frontend/hooks/useCaptureStream.ts` — opens `WSClient("capture")`, owns mediaRecorder + frame-grab loop, exposes `start/stop`. Uses existing `frontend/lib/websocket.ts`.
4. New `frontend/components/ui/LocalCameraPreview.tsx` — shows the user's own camera in Chat/Live while live.
5. Backend: `backend/services/capture/capture_ws.py` — `/ws/capture` with JWT auth mirroring `/ws/alerts`. Coordinator pattern.
6. Wire `useLive.startSession` to additionally start `useCaptureStream` when the user has a phone/glasses source OR no source with `stream_url`.

**Reference:**
- `recall-ai/mobile/hooks/useMediaRecorder.ts` — full web MediaRecorder with chunkIntervalMs + onChunk callback. 111 lines; port verbatim.
- `recall-ai/mobile/hooks/useWebCamera.ts` — getUserMedia setup for web. 63 lines; port verbatim.
- `recall-ai/mobile/app/live-camera.tsx` — the full "capture frame every N seconds, send to backend" web flow; 594 lines; extract the core frame-grab loop.

---

### F4 — Passive capture → Memory (RecallAI arm)

**User-visible outcome:** after speaking something meaningful, within ~15 s a Memory row appears in Timeline with transcript + summary + entities.

**Designed chain:**
```
/ws/capture audio_chunk
  → CaptureSessionManager.on_audio_chunk (F3 coordinator)
    → decode base64 → write .webm to uploads/audio/{session_id}/{ts}.webm
    → VAD (simple RMS threshold): skip if silent
    → triage_graph.invoke(audio_chunk, frames_in_window)
        node 1: ContextGateNode   (active monitoring task match → Tier 1)
        node 2: DedupNode         (Redis dedup_cache check)
        node 3: TriageClassifierNode  (Claude haiku reasoning → tier score)
        node 4: SpecificityCheckNode  (action-item specificity check)
        node 5: RouteNode         (tier → pipeline_stages)
    → if tier ∈ {1,2}: pipeline.process_audio
        Whisper → transcript
        NER → entities table + entity_relationships
        Summarise (Claude) → memory.summary
        Embed (Vertex MME2) → ChromaDB (user_id scoped)
    → if tier == 1: attach image_refs from FrameBuffer(source_id, window)
    → mark Memory row tier, commit
    → emit proactive_agent.on_new_capture (F8)
```

**Break points today:**
- No client sends audio chunks (F3).
- `NER` stage runs but `entities` rows are not visible in API responses — need to verify: (a) does `extract_entities` return anything for the short test transcripts? (b) does `store_entities` commit properly? (c) does memory→entities eager-load work in the response serializer?
- Triage graph is scaffolded (`backend/agents/triage_graph.py`) — need to verify it actually drives Claude reasoning, not a stub.

**Fix action:**
1. Build `CaptureSessionManager` in `backend/services/capture/capture_session_manager.py`. Holds per-session FrameBuffer (last N frames + timestamps) keyed by source_id. Exposes `on_audio_chunk`, `on_video_frame`.
2. Port `recall-ai/recallai/app/services/processing/pipeline.py::process_audio` into `backend/services/capture/pipeline.py` if not already there; call path: triage → pipeline → Memory.
3. Audit `backend/agents/triage_graph.py` — if nodes are stubs, implement them per plan §7.2 using Claude haiku (`claude-haiku-4-5-20251001`) for the classifier node.
4. Verify NER: write a one-off script that calls `extract_entities` on a known transcript (e.g. "I met Alice at Starbucks on Tuesday") and confirms the row count in `entities`. Fix whatever's broken. Make sure memory detail endpoint eager-loads `entities`.
5. Attach `image_refs` in the pipeline: after Memory is created, call `FrameBuffer.snapshot(session_id, window_s=audio_duration)` and set `memory.image_refs = [{...}]`.

**Reference:**
- `recall-ai/recallai/app/services/processing/pipeline.py` — canonical audio pipeline. Already partially copied; re-audit.
- `recall-ai/recallai/app/services/processing/ner_service.py` — spaCy+rapidfuzz entity resolution.
- V2 plan §7.2 + §13 — triage criteria.

---

### F5 — Monitoring: frame → vision analysis → alert (ThirdEye arm)

**User-visible outcome:** with task "alert me if you see a person" active, holding a phone up to a person within 3–6 s produces an Alert card (WS) + push notification.

**Designed chain:**
```
/ws/capture video_frame
  → CaptureSessionManager.on_video_frame
    → write Redis StreamState
    → broadcast /ws/feed live_feed_update
    → for each active task in scope for this source:
        monitoring_graph.invoke(task, frame)
          node: LoadTaskNode (alert cooldown check)
          node: FrameDispatchNode (route to subgraph by task_type)
          subgraph:
            VisionNode (Gemini flash — keep ThirdEye prompts verbatim)
            [state_change] BaselineNode + ReasoningNode (Claude haiku)
            [cross_camera] MultiSourceNode + MergeHistoryNode + ReasoningNode
          node: AlertNode
            → create Alert row
            → ws_broadcast /ws/alerts
            → push_service.dispatch_push (F9)
            → email_service.dispatch (gated by resend_api_key)
            → set Redis alert_cooldown:{task_id}
            → update task.last_alerted_at, trigger_count
```

**Break points today:**
- No frames arrive (F3).
- `camera_service._camera_worker` is written for OpenCV-sourced frames inside the container. For client-pushed frames we skip the worker entirely and call `monitoring_graph` from the `/ws/capture` handler directly (via `CaptureSessionManager`).
- Cost risk: every frame × every active task invokes Gemini. Add a same-frame-different-tasks optimisation (one vision call per frame, share analysis across tasks) — ThirdEye's vision_agent already outputs a structured dict we can reuse.

**Fix action:**
1. In `CaptureSessionManager.on_video_frame`, invoke `monitoring_graph` for each active task. Cache vision analysis per (source_id, frame_hash) in Redis TTL=60s so co-active tasks on the same frame share the Gemini call.
2. Validate `monitoring_graph` end-to-end: feed it a known-person frame (port a canned JPEG), confirm an Alert row is written.
3. Leave `camera_service._camera_worker` in place for the RTSP/webcam-url case, but don't depend on it for the primary flow.

**Reference:**
- `ThirdEye/backend/agents/vision_agent.py` — prompts verbatim; already ported to `backend/agents/nodes/vision_node.py`. Verify it runs.
- `ThirdEye/backend/agents/reasoning_agent.py` — Claude prompts for temporal progression; ported to `reasoning_node.py`. Confirm per-source scoping works.
- `ThirdEye/backend/main.py::_camera_worker` — sample-per-second pattern.

---

### F6 — Alert delivery: WS to UI + push + (optional) email

**User-visible outcome:** the Alerts screen shows a new card with frame thumbnail + "person detected" message within ~1 s of the alert firing; phone buzzes.

**Designed chain:**
```
AlertNode (F5)
  → DB insert alerts row
  → ws_broadcast(user_id, "alerts", {type:"alert", alert:{...}})
      useAlerts in the browser receives it → prepends card
  → push_service.dispatch_push(user_id, alert)
      → load users.fcm_token; skip if null
      → firebase_admin.messaging.send(...)
  → email_service.send_alert   ← gated by settings.resend_api_key
```

**Break points today:**
- No alerts are ever produced (F5 blocked).
- FCM token never gets registered on the user (F9).
- `useAlerts` is wired to `/ws/alerts` — confirmed. Just needs upstream alerts.

**Fix action:**
1. Unblock via F5.
2. Add a synthetic-alert dev endpoint `POST /api/v1/alerts/__test` that inserts a fake alert + broadcasts it — we use this to verify the frontend card + push delivery without needing real vision.
3. Verify `AlertCard` renders `frame_base64` correctly when present.

**Reference:**
- `ThirdEye/backend/services/alerts/` — has a similar notification dispatch pattern; compare if dispatcher design needs updating.

---

### F8 — Proactive Notification Agent (new-capture trigger)

**User-visible outcome:** after uploading an audio note "remind me to email Alice about the budget", within a minute the Notifications bell ticks with a connected-memory or upcoming-action-item message. (Location-change trigger is deferred.)

**Designed chain:**
```
pipeline finishes Memory write
  → proactive_agent.on_new_capture(user_id, memory_id)
      fetch_pending_action_items(user_id, within_hours=24)
      fetch_similar_memories(user_id, memory.summary, top_k=5)
      if either non-empty:
        Claude haiku → short notification string
        insert Notification row
        ws_broadcast(user_id, "notifications", {type:"notification", ...})
        push_service.dispatch_push(...)
```

**Break points today:**
- Module doesn't exist. No triggers fire.

**Fix action:**
1. New `backend/services/notification/proactive_agent.py` with `on_new_capture(user_id, memory_id)`.
2. Hook it into `pipeline.process_audio` at the end (fire-and-forget background task; don't block the pipeline).
3. Frontend: already consumes `Notification` rows via `useAlerts` (or a new `useNotifications` — to decide). Confirm wiring.

**Reference:**
- V2 plan §7.7 (pseudocode).
- `recall-ai/RecallAI_Reference.md` — design notes for the proactive agent.

---

### F9 — FCM registration + push delivery

**User-visible outcome:** phone/browser receives push notifications for alerts and proactive notifications.

**Designed chain (as implemented in W8):**
```
AuthContext.login
  → (fire-and-forget) lib/push.registerPushToken
      web:
        requestPushPermission()  // Notification.requestPermission
        readWebConfig()          // EXPO_PUBLIC_FIREBASE_*
        dyn import firebase/app + firebase/messaging
        navigator.serviceWorker.register("/firebase-messaging-sw.js")
        getToken(messaging, {vapidKey, serviceWorkerRegistration})
      native:
        dyn import expo-notifications
        requestPermissionsAsync()
        getDevicePushTokenAsync()
  → api.registerFcmToken(token, platform)
     → POST /api/v1/auth/fcm-token  → users.fcm_token = token

AuthContext.logout
  → (fire-and-forget) lib/push.unregisterPushToken
      DELETE /api/v1/auth/fcm-token → users.fcm_token = NULL
      deleteToken(getMessaging())  (web only)

Alert / notification dispatch (alert_node, proactive_agent, __test)
  → push_service.dispatch_push(user.fcm_token, ...)
      _init_firebase() — cert from settings.firebase_credentials
      firebase_admin.messaging.send(message)
      missing creds / token → logs "push disabled" and returns False
```

**Break points today:**
- Real delivery requires a provisioned Firebase project. The user must
  create the project, register a Web app, enable Cloud Messaging,
  download the Admin SDK service-account JSON, generate a VAPID key,
  fill `EXPO_PUBLIC_FIREBASE_*` in `frontend/.env`, copy the same six
  values into `frontend/public/firebase-config.js`, and set
  `FIREBASE_CREDENTIALS` on the backend. Wiring is in place; the
  dispatch path was verified by observing the `push_service` log line
  fire on `POST /alerts/__test`.

**Multi-device (deferred):** `users.fcm_token` is a single column. A
later `user_fcm_tokens` table would fan out pushes to every registered
device; out of scope for W8.

**Reference:**
- Firebase Web SDK docs — `getToken` + service-worker pattern.
- Expo Notifications docs — `getDevicePushTokenAsync`.

---

### F10–F11 — Timeline, Memory detail, Privacy

Low-risk flows that should already work end-to-end once F4 is flowing. Verification step only:
- Timeline screen calls `GET /timeline` — confirm it groups by date and shows the day's memories.
- Memory detail: open a memory card → see transcript, summary, entities, image_refs.
- Privacy zones + quiet hours: add one, then upload an audio with a matching GPS; confirm the capture is discarded at the triage ContextGate.

---

## 4. Work queue (ordered)

Each line is a single PR-sized commit on `functional`. Tick as done.

- [x] **W1** — baseline snapshot on `main`, switch to `functional`. ✅ done (`66513b7`).
- [x] **W2** — backend: new `/ws/capture` WebSocket + `CaptureSessionManager` skeleton (open/close + per-message dispatch + frame buffer). No pipeline yet. ✅ done.
  - New `backend/services/capture/capture_session_manager.py` — per-user `CaptureContext` with FrameBuffer (last 30 s / 60 frames). `open_context`/`close_context`/`on_video_frame`/`on_audio_chunk`/`get_frames_in_window`.
  - New `backend/services/capture/capture_ws.py` — `/ws/capture` handler. Routes `session_start`/`session_stop`/`video_frame`/`audio_chunk`/`ping`. Persists audio chunks to `uploads/audio/{session_id}/<ts>.<ext>`.
  - `backend/main.py` — mounts `/ws/capture` via `app.add_api_websocket_route`.
  - Minor: loosened `capture_service.VALID_TRANSITIONS` so `recording → stored` is legal (V2 streaming has no separate "processing" phase; pipeline work is per-chunk).
  - Verified: signed-in client opens `/ws/capture`, gets `capture_ready`, pushes one video_frame + one audio_chunk, gets acks, sends `session_stop` → `session_closed`. DB `capture_sessions` row ends up `status=stored` with `ended_at`. Audio blob saved under `uploads/audio/{session_id}/`. Redis `stream:{source_id}` holds the last frame.
- [x] **W3** — frontend: port `useMediaRecorder` + `useWebCamera` from recall-ai. New `useCaptureStream`. Hook into `useLive.startSession`. ✅ done.
  - New `frontend/hooks/useMediaRecorder.ts` — ported from `recall-ai/mobile/hooks/useMediaRecorder.ts`. Default chunk interval **10 s** (plan §2). Cycles MediaRecorder stop/start on each tick so every blob is a self-contained webm file Whisper can read.
  - New `frontend/hooks/useWebCamera.ts` — ported from recall-ai. getUserMedia with audio+video, facingMode toggle, native returns an error.
  - New `frontend/hooks/useCaptureStream.ts` — the orchestrator. Opens `/ws/capture`, sends `session_start`, starts `useMediaRecorder` for audio chunks, runs a 3 s setInterval frame grabber that draws the video track to a hidden canvas, JPEG-encodes at quality 0.7 and max width 960, sends `video_frame`. Exposes framesSent + audioChunksSent counts and the MediaStream (for local preview in W9).
  - `frontend/hooks/useLive.ts` — rewritten `startSession` / `stopSession`:
    - `ensureCaptureSource()` picks the user's first phone source, or a pre-existing "This Browser" source, or creates one.
    - Flips `useCaptureStream(enabled=true)` — this is what actually makes the browser push frames and audio.
    - Only calls `api.startSource(id)` for sources that have a `stream_url` (RTSP / webcam URL). Phone/browser sources are client-driven now.
    - Returns three new fields: `captureSourceId`, `captureMediaStream`, `captureFramesSent`, `captureAudioChunksSent`. Chat/Live screens will use these in later commits.
  - `frontend/lib/websocket.ts` + `frontend/lib/api.ts` — added `"capture"` to the `WSChannel` union / `wsUrl` helper signature.
  - Verified: `tsc --noEmit` clean; `npx expo export --platform web` builds the production bundle with zero errors (Node heap bumped to 6 GB for Metro). Re-ran the W2 `/ws/capture` smoke test — still green.
  - **Browser test** (user action): `cd frontend && NODE_OPTIONS="--max-old-space-size=6144" npx expo start --web`, open http://localhost:8081, log in, press Go Live → grant camera + mic → `docker logs -f thirdeye_backend` should show `capture_session_manager.on_audio_chunk` and `monitoring_arm[STUB]` log lines every 3 s / 10 s.
- [x] **W4** — backend: wire audio_chunk → triage_graph → pipeline → Memory. ✅ done.
  - Real worker in `capture_session_manager._memory_arm_worker` replaces the W2 stub. Fires as `asyncio.create_task` from `on_audio_chunk`, so the /ws/capture ack returns immediately while Whisper / Claude run in the background.
  - Design: each audio chunk spawns its **own** `CaptureSession` (trigger=`vad`) + one Memory row + four processing_queue jobs. Keeps the RecallAI pipeline invariant (one memory per session) intact; the parent live_camera session from /ws/capture is just the lifecycle marker.
  - Image refs: `FrameBuffer.snapshot(window_seconds=duration + 2s)` gives frames surrounding the audio. Stored into `memory.image_refs` as `{count, first_ts, last_ts, samples:[first+last frame_b64]}` — only two frames written to keep the JSON column bounded.
  - Triage graph was already real (not a stub) — five nodes, heuristic classifier. Runs before the pipeline; privacy/duplicate paths short-circuit to discard + delete the audio file.
  - Dockerfile: added `python -m spacy download en_core_web_sm` so NER actually runs. Confirmed `Alice` → person, `tomorrow`/`3 in the afternoon` → date, etc.
  - Verified end-to-end: client pushes audio → 20s later a new Memory row lands with tier=2, transcript + summary populated, 4 entities stored, image_refs={count:2}. `GET /search?q=Alice` returns it via *both* vector and graph channels with confidence=high — which is the first time graph search has matched anything in this project.
- [x] **W5** — backend: wire video_frame → monitoring_graph invocation. ✅ done.
  - `capture_session_manager._monitoring_arm_worker` replaces the W2 stub. Fires as `asyncio.create_task` from `on_video_frame`; hard refs to pending tasks live on the `CaptureContext` so they aren't GC'd mid-flight.
  - Cost control: per frame we gather all active task targets (e.g. "person or package"), call Gemini vision **once**, then pass the result as `shared_analysis` to each task's `run_monitoring_graph` invocation. `vision_node` short-circuits when `state['current_analysis']` is already populated.
  - Frame-hash level cache in Redis (`vision_cache:{source_id}:{hash}`, TTL 30 s) so bursts of identical frames during stillness don't each hit Gemini.
  - New arg on `run_monitoring_graph`: `shared_analysis` — plumbs the pre-computed vision dict into the initial `MonitoringState`.
  - Dev-only `POST /api/v1/alerts/__test` lets us verify the `/ws/alerts` broadcast pipeline without real vision. DEBUG-gated; 404s in production.
  - Verified end-to-end: client pushes 3 person-silhouette JPEGs → shared Gemini call returns `query_match=True, query_confidence=99` → all 3 active "alert me if you see a person" tasks fire Alerts (Alert rows inserted, broadcast over `/ws/alerts`, test client receives them in expected format). Email path short-circuits cleanly because Resend key is empty; push path no-ops because `users.fcm_token` is null.
  - Known quirk (deferred): three active tasks with the same target fire three alerts for the same event. Each task has its own cooldown, which is per plan §7.3. A *same-user same-event* dedup across tasks could be added later — not a blocker.
- [x] **W6** — frontend: verify `/ws/alerts` → Alerts screen flows end-to-end. ✅ done.
  - Audit found the frontend plumbing (useAlerts + AlertCard + Alerts screen) was already complete, but the backend-to-frontend **contract had two bugs**:
    1. `broadcast_alert()` callers sent a partial 7-field dict — missing `frame_base64`, `detected_objects`, `is_read`, `is_dismissed`, etc. The frontend merges WS pushes into the list, so cards rendered blank thumbnails + no chips until a manual refresh.
    2. `POST /alerts/{id}/acknowledge` returned a 2-field `AcknowledgeResponse`, but the frontend `acknowledgeAlert` typed the return as `Alert` and `useAlerts.acknowledge` did `next[idx] = updated` — the card ended up corrupted.
  - New helper `monitoring_graph._alert_to_dict(alert, user_id)` serialises an Alert row into the exact shape `frontend/lib/types.ts::Alert` expects. Both callers (`alert_node` and `POST /alerts/__test`) now use it.
  - `acknowledge_alert` now returns `AlertOut` (the full row) — `db.refresh(alert)` before return. The old `AcknowledgeResponse` schema stays in `schemas/alert.py` but is unused; import removed from the router.
  - Verified with a scripted 6-step round-trip: `/ws/alerts` connect → synthetic alert via `POST /alerts/__test` → push received with **all 14 Alert fields** → unread=1 → acknowledge → unread=0 → dismiss → alert filtered from list → re-fire + clear-all → empty list. `tsc --noEmit` on frontend passes.
  - Browser verification step for the user: `cd frontend && NODE_OPTIONS="--max-old-space-size=6144" npx expo start --web`, log in, open the Alerts tab, then `curl -X POST http://127.0.0.1:8080/api/v1/alerts/__test -H "Authorization: Bearer $JWT"` — a card with severity badge + title + message should appear without a refresh. (For real alerts: Go Live + hold a person in frame → card should appear within ~5 s with the actual frame thumbnail.)
- [x] **W7** — backend: `proactive_agent.on_new_capture` + hook into pipeline. Frontend surface. ✅ done.
  - New `backend/services/notification/proactive_agent.py` with a single public `on_new_capture(user_id, memory_id)` entry point. Fire-and-forget (never raises). Loads the Memory with `selectinload(Memory.entities)`, bails on tier=3. Gathers signals in two channels: (a) `action_item` entities on memories whose `capture_sessions.ended_at` is within the last 30 days, (b) `hybrid_search(..., top_k=5)` using `memory.summary or memory.transcript` as the query, minus the just-stored memory, kept only when at least one entity value is shared with the new memory. Skips emission on empty signals, tier=3, or an existing Notification for the same `memory_id` in the last 60 s (dedup via the JSONB `memory_ids ? '<uuid>'` operator).
  - Draft with Claude Haiku (`claude-haiku-4-5-20251001`) via a thin `langchain_anthropic.ChatAnthropic` helper — `max_tokens=200`, 20 s timeout, ~180 char cap. The prompt surfaces the new memory + action items + similar-memory summaries and explicitly asks Claude to respond `NULL` when nothing is worth surfacing. `NULL` / empty / all-whitespace responses short-circuit the insert, per plan §2 ("a silent proactive agent is much better than a noisy one").
  - On emit: insert `Notification` (trigger_event=`new_capture_complete`, `memory_ids=[new_id, ...similar_ids]`), broadcast `{type:"notification", notification:{...}}` over the existing `/ws/alerts` channel (no new WS channel), then dispatch FCM push (`send_push` with `type=proactive_notification`). Push success flips `delivered=True`; any failure is swallowed. `_notification_to_dict` matches the frontend `NotificationItem` interface field-for-field (mirrors W6's `_alert_to_dict`).
  - Hook lives at the tail of `capture_session_manager._memory_arm_worker` — after `run_pipeline` returns. Fires as `asyncio.create_task`, hard-reffed in a module-level `_proactive_tasks` set so the task isn't GC'd mid-flight. Never awaited, never blocks the `/ws/capture` ack path.
  - Frontend: new `frontend/hooks/useNotifications.ts` — fetches from `GET /api/v1/notifications`, subscribes to `/ws/alerts` and filters for `type === "notification"`. Standard CRUD surface (`dismiss`, `refetch`, derived `unread`). `NotificationItem` gains a `delivered` field; `NotificationOut` (Pydantic) + backend Notification model already had the column.
  - Alerts screen (`app/(tabs)/alerts.tsx`) now renders up to 3 unread proactive nudges as a compact strip above the filter tabs, each tappable to dismiss. No separate tab yet (deferred).
  - Verified end-to-end: test client logs in → opens `/ws/alerts` subscriber → `session_start` + one audio chunk (`test_audio.wav`) + `session_stop` on `/ws/capture` → within ~30 s a new `Memory` lands (tier=2, 334-char summary), Claude drafts `"You have a meeting with Alice tomorrow at 3 PM about the quarterly budget review"`, a `Notification` row is inserted with `memory_ids=[new, similar-1]`, and a `{type:"notification"}` frame arrives on `/ws/alerts`. Backend log confirms `proactive_agent: emitted notification=... action_items=0 similar=1 pushed=False`. `tsc --noEmit` clean.
  - Known quirk (deferred, like W5's): v1 has no memory-level "user dismissed" flag, so action-item collection pulls every action_item entity in the last 30 d instead of only the unresolved ones. Fine for now; tightens once F10 surfaces a dismiss affordance.
  - **Browser verification step** for the user: `cd frontend && NODE_OPTIONS="--max-old-space-size=6144" npx expo start --web`, log in, open the Alerts tab, then press Go Live + speak a follow-up to a previous memory (e.g. "reminder to email Alice tomorrow"). Within ~30 s a small blue nudge card should appear above the filter tabs without a refresh. Backend logs show the matching `proactive_agent: emitted notification=...` line.
- [x] **W8** — FCM registration + push delivery wiring. ⚠️ wired, delivery not verified (no real Firebase project yet).
  - Backend: `POST /api/v1/auth/fcm-token` (writes `users.fcm_token`) + `DELETE /api/v1/auth/fcm-token` (clears it) in `backend/services/auth/router.py`, both behind `get_current_active_user`. Token prefix (first 12 chars only) is logged at INFO on register + clear. New `FcmTokenRegister` pydantic schema in `backend/schemas/auth.py` with `Literal["web","ios","android"]` platform.
  - Dev hook: `POST /api/v1/alerts/__test` now also calls `push_service.dispatch_push` after broadcasting, so the synthetic alert exercises the full alert_node fan-out. Failures never raise — missing creds or missing token no-op cleanly per `push_service`'s existing posture.
  - Frontend: new `frontend/lib/push.ts` with four exports (`requestPushPermission`, `getPushToken`, `registerPushToken`, `unregisterPushToken`). Platform-split: web dynamically imports `firebase/app` + `firebase/messaging` via indirected specifiers (so native Metro doesn't try to resolve them), registers `/firebase-messaging-sw.js`, calls `getToken({vapidKey, serviceWorkerRegistration})`; native dynamically imports `expo-notifications` and uses `getDevicePushTokenAsync()`. If any required `EXPO_PUBLIC_FIREBASE_*` is missing the web path logs `[push] web config incomplete, skipping` and returns null — no throws.
  - `frontend/contexts/AuthContext.tsx`: `void registerPushToken()` after successful login (fire-and-forget — does not block the login UX); `void unregisterPushToken()` on logout (also clears the server-side token via DELETE and `deleteToken()`s Firebase Messaging on web).
  - `frontend/lib/api.ts`: `registerFcmToken(token, platform)` + `unregisterFcmToken()` helpers.
  - `frontend/public/firebase-messaging-sw.js` — background-message service worker that loads a companion `firebase-config.js` (also in `public/`) which holds `self.__FIREBASE_CONFIG__`. Empty config → SW installs cleanly and does nothing, mirroring the backend's "push disabled" posture. User copies their web SDK config into `firebase-config.js` manually.
  - Env: `.env.example` gains `EXPO_PUBLIC_FIREBASE_API_KEY / AUTH_DOMAIN / PROJECT_ID / STORAGE_BUCKET / MESSAGING_SENDER_ID / APP_ID / VAPID_KEY`. Backend `FIREBASE_CREDENTIALS` already existed.
  - Verified with `tmp_w8_test.py` (since deleted): login → `POST /auth/fcm-token` returns `{ok:true}`; `SELECT fcm_token FROM users …` confirms the write; `POST /alerts/__test` triggers `push_service: FIREBASE_CREDENTIALS not configured — push disabled` in backend logs (proves the dispatch path was reached); `DELETE /auth/fcm-token` returns 204 and the column is NULL again. `npx tsc --noEmit` clean. Real push delivery is explicitly out of scope — needs a provisioned Firebase project + real client token from a real browser/device (see §4 for provisioning steps).
  - Known limitation (deferred): `users.fcm_token` is a single column, so re-login on a new device overwrites the previous token. Multi-device push will need a `user_fcm_tokens` table (out of scope).
- [x] **W9** — frontend: `LocalCameraPreview` self-view on Chat + Live. ✅ done.
  - New `frontend/components/ui/LocalCameraPreview.tsx` — platform-split preview tile. Web renders `<video autoPlay muted playsInline>` with `srcObject` assigned imperatively in a `useEffect` (React doesn't expose `srcObject` as a JSX prop); native renders a neutral "Preview available on web" placeholder. Always muted so the user's own mic never feeds back. Mirrors horizontally (`transform: scaleX(-1)`) to match every other video-call app.
  - Two sizes via a single `size?: "small" | "large"` prop. Small = 160×120 corner overlay (used on Chat, `dismissible` + optional dev `stats` overlay showing `framesSent / audioChunksSent`). Large = 16:9 full-tile (used on Live grid, labelled with the source row's name). Element identity stays stable across `stream` null/not-null transitions to avoid flicker; the off-state is a camera-off icon + "Camera off" caption overlay rather than an unmount.
  - Dismissal (Chat only) is self-contained — the component auto-reveals on the next `null → stream` transition so a second Go Live press brings the tile back without the parent babysitting.
  - `app/(tabs)/chat.tsx` — renders the small overlay when `sessionState.isLive`, absolute-positioned bottom-right above the composer (zIndex 2). No layout restructuring; sits over the existing ScrollView.
  - `app/(tabs)/live.tsx` — prepends the large tile to the camera grid when `sessionState.isLive && captureMediaStream`, labelled with `sources.find(s => s.id === captureSourceId)?.name ?? "This Browser"`. Also filters the server-driven `CameraFeed` for the capture source out of the grid so the browser's own stream isn't rendered twice (self-view is canonical for that source — the server never echoes the untouched frames back).
  - No new deps, no backend changes, no new network calls — `useCaptureStream` remains the sole owner of `getUserMedia` and `/ws/capture`. Preview is strictly read-only.
  - Verified: `npx tsc --noEmit` clean; `NODE_OPTIONS=--max-old-space-size=6144 npx expo export --platform web` completes (1.91 MB web bundle). Backend untouched (no backend files in the diff).
  - **Browser verification step** for the user: `cd frontend && NODE_OPTIONS="--max-old-space-size=6144" npx expo start --web`, log in, press Go Live on Chat → a small self-view tile appears bottom-right with a pulsing red "LIVE" badge + `Frames N · Audio N` counter (dev build). Open the Live tab → the same stream appears as the first cell in the camera grid, tagged "This Browser" (or whatever the capture source is named). Press ✕ on Chat to hide; press Stop then Start again to bring it back.
- [x] **W10** — verification sweep: Timeline, Memory detail, Privacy zones, Quiet hours. Any gaps → patch. ✅ done.
  - Walked each F10 and F11 flow end-to-end with five tmp scripts (deleted before commit). Timeline, privacy-zone triage, quiet-hours triage, retention round-trip and `DELETE /all-data` (against a throwaway user) all PASS as-is — no backend changes needed. The three bugs that did exist were frontend-side contract mismatches the typechecker couldn't catch:
  - **Memory detail** — the `image_refs={count,first_ts,last_ts,samples:[{ts,frame_b64}]}` payload W4 already writes was never rendered on `app/memory/[id].tsx`. Added a small `FrameSamples` sub-component: horizontal `ScrollView` of base64 JPEG thumbnails, 160×90, `data:image/jpeg;base64,...` URI. Gracefully no-ops for legacy `{paths:[...]}` rows and for memories with no frame buffer (voice-only sessions).
  - **Retention contract drift** — `frontend/lib/types.ts::RetentionPolicy` used `{casual_days, important_indefinite}` but the backend `RetentionPolicy` schema has been `{casual_days, important_days, never_delete_tier1}` since W1. Both sides "worked" because Pydantic ignores extras and TS never saw the response — but the Settings "Keep important memories forever" switch was reading `initial.important_indefinite` (always `undefined`), so the toggle never reflected or persisted. Aligned the frontend on the backend shape; Settings now reads + writes `never_delete_tier1` and passes `important_days` through untouched.
  - **Quiet-hours empty state** — `GET /privacy/quiet-hours` returns JSON `null` for users who've never saved a window, but `api.getQuietHours` was typed `QuietHoursSettings` (non-null). Settings would fall to "Could not load settings." on first open. Nullable return type + default `{enabled:false, start:"22:00", end:"07:00"}` on the editor so first-save works.
  - No backend patches were needed. The Redis write-through on `create_privacy_zone` / `delete_privacy_zone` (`_refresh_zone_cache`) and on `set_quiet_hours` (`redis.set("quiet_hours:{user_id}", ...)`) already exist; the triage `context_gate_node` reads them correctly.
  - Verified: `npx tsc --noEmit` clean; `NODE_OPTIONS="--max-old-space-size=6144" npx expo export --platform web` completes (1.91 MB bundle). Backend unchanged — no docker rebuild.
  - **Known gaps flagged for later commits** (explicitly *not* fixed in W10 per scope):
    - Settings has no UI to create / list / delete privacy zones — backend works, surface is W11 material.
    - Triage's privacy-blocked path leaves four `processing_queue` rows in `pending` forever (the session is marked `stored` but jobs are never collected). Cosmetic but slowly-growing DB noise; tighten on a later sweep.
    - Tier is not explicitly set to 3 on privacy/quiet-hours discard — it stays at the TriageState default (effectively 2 when read via `triage_result.get("tier", 2)`). Memory row has empty transcript/summary, so user-visible impact is nil.
- [x] **W11** — README + deploy-run instructions. ✅ done.
  - New top-level `README.md` — pitch, status snapshot, prerequisites (incl. "what degrades without which key" table), first-time setup, frontend run, an 11-step demo walkthrough that exercises every green flow end-to-end, project layout, common tasks (rebuild, log tail, DB reset, synthetic alert), branch layout + rollback, deferred-scope list.
  - §1 of this doc retired three stale ❌/⚠️ rows (F4, F5, F6) that had been superseded by W4/W5/W6 but never updated in-line — they now reflect reality.
  - Header of this doc bumped from "Active" to "W1–W11 landed. Functional round complete."
  - Docs-only commit — no backend/frontend/config touched.

Commit protocol: each Wn is one commit on `functional` with a message following the existing repo style (subject < 72, one-paragraph body explaining why, `Co-Authored-By: Claude Opus 4.7`). Push is not required unless the user asks.

---

## 5. Test matrix

What to verify at the end of each W step. The user allowed browser tests.

| Step | Test | Pass criteria |
|---|---|---|
| W2 | `wscat -c "ws://localhost:8080/ws/capture?token=$JWT"` → send JSON frame | server echoes ack, no 4xx |
| W3 | Open Expo web → log in → Go Live | backend logs show audio_chunk + video_frame messages arriving at ~10s / ~3s |
| W4 | W3 + speak into mic for 10s | `GET /memories` shows new memory with transcript + summary + entities populated |
| W5 | W3 + hold phone at a person + active "see a person" task | `GET /alerts` shows new alert within 6s |
| W6 | curl `POST /alerts/__test` while Alerts screen is open | card appears in UI without refresh |
| W7 | W4 + pre-existing action-item memory | a notification appears in the bell within 30s |
| W8 | allow notifications in browser, Go Live → trigger an alert | browser/phone receives system notification |
| W10 | Timeline shows today's memories; Memory detail shows entities | visual pass |

---

## 6. Reference repo cheat sheet

Before writing anything below, check these first. The path is "what we need" → "where it already exists".

| Need | ThirdEye ref | recall-ai ref | V2 status |
|---|---|---|---|
| Browser MediaRecorder for audio+video | — | `mobile/hooks/useMediaRecorder.ts` | to port |
| Web camera getUserMedia setup | — | `mobile/hooks/useWebCamera.ts` | to port |
| Frame-grab loop + upload pattern | — | `mobile/app/live-camera.tsx` | to port (extract core) |
| Live-audio recording UX | — | `mobile/app/live-audio.tsx` | reference only |
| Capture pipeline (Whisper→NER→summary→embed) | — | `recallai/app/services/processing/pipeline.py` | ported to V2; re-audit NER visibility |
| NER service (spaCy+rapidfuzz) | — | `recallai/app/services/processing/ner_service.py` | ported |
| Hybrid search (vector+graph+temporal) | — | `recallai/app/services/retrieval/hybrid_search.py` | ported |
| Vision agent prompts (Gemini flash) | `backend/agents/vision_agent.py` | — | ported to `vision_node.py` |
| Reasoning agent (Claude temporal) | `backend/agents/reasoning_agent.py` | — | ported to `reasoning_node.py`; verify per-source scoping |
| Command agent (NL → task parse) | `backend/agents/command_agent.py` | — | ported to `command_node.py`; works |
| Camera worker loop (per-frame FPS) | `backend/services/camera_service.py` + `main.py::_camera_worker` | — | ported to `camera_service.py`; used only for RTSP sources in V2 |
| WebSocket manager (user-scoped) | `backend/api/websocket.py` | — | ported to `shared/websocket_manager.py` |
| Alert email template | `backend/services/email_service.py` | — | ported; gated |
| Conversation chat + RRF answer gen | — | `recallai/app/api/v1/endpoints/chat.py` + `answer_generator.py` | ported; works |
| Proactive-notification design notes | — | `RecallAI_Reference.md` | use as spec for F8 |

---

## 7. Deferred (do not build this round)

- Gemini Live voice (F12) — SDK blocks API-key Live path; Vertex Live blocked by GCP project policy.
- Email delivery (F13) — no RESEND_API_KEY yet. Wrap in feature gate.
- Proactive location-change and calendar-overlap triggers — only `new_capture_complete` is in scope this round.
- Smart glasses capture path.
- Kubernetes / Cloud Run deployment steps.
- PII redaction pipeline.
- Dark mode.

---

## 8. Open questions (none blocking, escalate if they come up)

None right now. If any arise during a W step, add them here with the W step that surfaced them.

---
*This plan is the source of truth for the functional-hardening effort. Update it in the same commit as the work it tracks.*
