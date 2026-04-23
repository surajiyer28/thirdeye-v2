# Third Eye V2

Ambient intelligence platform that connects a camera + microphone stream to a unified AI backend and does three things at once:

1. **Passive capture** — every audio chunk runs through a triage agent that decides whether it's worth keeping. Kept memories land in Postgres with transcript, Claude summary, NER entities, and frame thumbnails.
2. **Background monitoring** — user-defined natural-language tasks ("alert me if you see a person") run against every video frame via Gemini vision. Matches fire alerts over WebSocket + optional push.
3. **Memory-grounded chat** — ask a question; the answer is retrieved by hybrid search (vector + knowledge graph + temporal) and grounded in your actual memories with source citations.

One Go Live button starts all three at once.

---

## What's actually wired

A complete map of every user-visible flow lives in [`docs/functional_plan.md`](docs/functional_plan.md) §1. The short version:

| Flow | Status |
|---|---|
| Auth (signup → verify → login) | ✅ works |
| Source registration | ✅ works |
| Go Live → browser camera + mic streaming to backend | ✅ works (self-view preview included) |
| Passive capture → Memory row (transcript, summary, entities, image_refs) | ✅ works |
| Monitoring tasks → Gemini vision → Alert + WS + push | ✅ works |
| Text chat grounded in memory (hybrid search + Claude answer) | ✅ works |
| Proactive Notification Agent on new-capture trigger | ✅ works |
| Timeline + Memory detail UI | ✅ works |
| Privacy zones + quiet hours | ✅ backend (Settings UI deferred) |
| FCM push delivery | ⚠️ wired, real delivery needs a provisioned Firebase project |
| Live voice (Gemini Live) | ⏸ deferred — SDK path blocked; falls back to text chat |
| Resend email notifications | ⏸ deferred — no API key yet |

If you want to understand *why* things are wired the way they are, start with `docs/thirdeye_v2_plan.md` (the original design doc) and then `docs/functional_plan.md` (what was broken, what got fixed, and in what order).

---

## Prerequisites

- **Docker Desktop** — backend runs in docker-compose.
- **Python 3.11** — for local Alembic runs + optional venv-driven testing.
- **Node ≥ 20** — for the Expo web frontend.
- **API keys** — see "What degrades without which key" below.

API keys needed:

| Key | Required for | Degrades gracefully without? |
|---|---|---|
| `ANTHROPIC_API_KEY` | Claude — summarisation, chat answers, triage reasoning | ❌ hard dep |
| `OPENAI_API_KEY` | Whisper STT | ❌ hard dep for audio path |
| `GEMINI_API_KEY` + `GOOGLE_CLOUD_PROJECT` + ADC | Gemini vision, Vertex embeddings | ❌ hard dep for video path |
| `FIREBASE_CREDENTIALS` | FCM push delivery | ✅ push no-ops silently when absent |
| `RESEND_API_KEY` | Email delivery | ✅ email no-ops silently when absent |
| `EXPO_PUBLIC_FIREBASE_*` | Web push on the frontend | ✅ registration skips cleanly when absent |

Google Cloud access uses Application Default Credentials; the compose file mounts `%APPDATA%\gcloud` (or `~/.config/gcloud`) into the backend container read-only. Run `gcloud auth application-default login` once on the host if you haven't.

---

## First-time setup

```bash
# 1. Environment
cp .env.example .env
# fill in ANTHROPIC_API_KEY, OPENAI_API_KEY, GEMINI_API_KEY, GOOGLE_CLOUD_PROJECT,
# and a real SECRET_KEY. Leave the Firebase + Resend vars empty unless you have
# accounts set up — they no-op cleanly.

# 2. Infrastructure
docker compose up -d postgres redis chromadb

# 3. Database migrations (first time only)
python -m venv .venv
source .venv/Scripts/activate          # Git Bash / WSL on Windows
# source .venv/bin/activate              # macOS/Linux
pip install -r backend/requirements.txt
cd backend && alembic upgrade head && cd ..

# 4. Bring the backend up
docker compose build backend
docker compose up -d backend

# 5. Sanity check
curl -sf http://127.0.0.1:8080/health   # {"status":"ok"}
```

The backend is now listening on `:8080`. Live docs at `http://127.0.0.1:8080/docs`.

---

## Running the frontend

Expo web runs on the host (not in docker):

```bash
cd frontend
npm install
NODE_OPTIONS="--max-old-space-size=6144" npx expo start --web
```

Open the URL it prints (usually `http://localhost:8081`). The `NODE_OPTIONS` bump is a Metro memory workaround — if you're on a machine with < 16 GB RAM and still hit allocation errors, bump to `8192`.

Native (iOS / Android) builds are scaffolded but the capture pipeline is web-only this round. `npx expo start --ios` / `--android` will render the UI but Go Live won't stream.

---

## Demo walkthrough

Follow this to confirm every flow in one sitting.

1. **Sign up** → frontend shows a verification-required screen. Check `docker logs thirdeye_backend | grep "Verification link"` — the link is logged (Resend is deferred).
2. **Open the link** → account activated.
3. **Log in.**
4. **Create a monitoring task** on the Monitor tab: enter *"alert me if you see a person"* → confirm the persistence modal → task appears as Active.
5. **Press Go Live** on the Chat tab → browser prompts for camera + mic permission → grant both → a small **self-view** appears in the corner. In the Live tab, a full-size "This Browser" tile appears first in the grid.
6. **Speak something specific** like *"I'm meeting with Alice tomorrow at 3 PM"* → wait ~20 s.
7. **Check the Timeline tab** — a new memory appears under today's date with the transcript and a Claude-generated summary. Tap it to see entities (Alice as a person, tomorrow as a date) and the frame thumbnails captured during the audio window.
8. **Hold a person in frame** (yourself will do) → within ~5 s an **Alert** card appears in real time on the Alerts tab with the frame as a thumbnail.
9. **Back to Chat tab** → ask *"what did I say about Alice?"* → Claude answers with a citation to the memory from step 7.
10. **Proactive notification** — if step 6's memory triggered any pending action-items, a bell notification pops up within ~30 s of the memory landing.
11. **Press Stop Live** → capture halts, monitoring tasks stay running (persistent) or expire (ephemeral).

---

## Project layout

```
thirdeye-v2/
├── backend/                     # FastAPI + LangGraph + async SQLAlchemy
│   ├── agents/                  # triage_graph, monitoring_graph, conversation_graph
│   ├── services/
│   │   ├── auth/                # JWT, signup, FCM token registration
│   │   ├── capture/             # /ws/capture, CaptureSessionManager, pipeline
│   │   ├── conversation/        # /api/v1/chat, history, live WS fallback
│   │   ├── memory/              # /memories, /timeline, /search (hybrid + RRF)
│   │   ├── monitoring/          # /monitoring/tasks CRUD
│   │   └── notification/        # /alerts, /notifications, push + email
│   ├── models/                  # SQLAlchemy ORM (UUID PKs, all user_id-scoped)
│   ├── schemas/                 # Pydantic request/response types
│   └── alembic/                 # migrations
├── frontend/                    # Expo Router + react-native-web
│   ├── app/                     # file-based routing: (tabs), memory/[id], login, signup
│   ├── hooks/                   # useLive, useChat, useAlerts, useCaptureStream, useMediaRecorder, useWebCamera
│   ├── components/ui/           # CameraFeed, AlertCard, TaskCard, LocalCameraPreview
│   ├── contexts/                # AuthContext, ThemeContext, LiveContext
│   └── lib/                     # api.ts, websocket.ts, push.ts, types.ts
├── docs/
│   ├── thirdeye_v2_plan.md      # original design doc
│   ├── functional_plan.md       # what was broken → what got fixed, flow by flow
│   └── description.txt          # one-page product pitch
└── docker-compose.yml
```

---

## Common tasks

**Rebuild the backend after an edit:**
```bash
docker compose build backend
docker compose up -d --force-recreate backend
until curl -sf http://127.0.0.1:8080/health >/dev/null 2>&1; do sleep 2; done
```

**Tail backend logs live:**
```bash
docker logs -f thirdeye_backend
```

**Reset the database to empty:**
```bash
docker compose down -v
docker compose up -d postgres redis chromadb
cd backend && alembic upgrade head
docker compose up -d backend
```

**Fire a synthetic alert to verify the Alerts tab in the browser:**
```bash
JWT=$(curl -s -X POST http://127.0.0.1:8080/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"email":"you@example.com","password":"..."}' \
  | python -c "import sys,json; print(json.load(sys.stdin)['access_token'])")
curl -X POST http://127.0.0.1:8080/api/v1/alerts/__test \
  -H "Authorization: Bearer $JWT"
```
(The `/__test` endpoint only exists when `DEBUG=true`.)

---

## Branch layout & rollback

- `main` — frozen baseline snapshot of the as-built Phases 1–6 (commit `66513b7`).
  Nothing end-to-end works on this branch; it's the safety net.
- `functional` — all the hardening commits (W1 – W11). This is where working code lives.

To roll back to the frozen baseline: `git checkout main`.

History on `functional`:

```
W1  baseline snapshot on main, create functional
W2  /ws/capture WebSocket + CaptureSessionManager skeleton
W3  useMediaRecorder + useWebCamera + useCaptureStream wired into Go Live
W4  memory arm — audio chunk → triage → pipeline → Memory + entities + embeddings
W5  monitoring arm — video frame → Gemini vision → alert fan-out
W6  alert WS payload + ack response contract fixes
W7  Proactive Notification Agent on new-capture trigger
W8  FCM registration + push delivery wiring
W9  LocalCameraPreview self-view on Chat + Live
W10 verification sweep — Timeline, Memory detail, Privacy, Quiet hours
W11 README + deploy-run instructions
```

---

## What's deferred

None of these are broken; they're out of scope for the current functional round. They all degrade gracefully — the rest of the app works without them.

- **Gemini Live voice streaming** — the genai SDK's API-key Live path is 1011'ing and Vertex AI Live is blocked on this GCP project. `/ws/live` falls back to text chat.
- **Resend email delivery** — no `RESEND_API_KEY`. `email_service.send_alert` logs and returns.
- **FCM real delivery** — client registration + backend dispatch are both wired; delivery requires a provisioned Firebase project + VAPID key in `.env`. Without it, `push_service` no-ops per-call and logs once.
- **Location-change + calendar-overlap proactive triggers** — only `new_capture_complete` is in; the other two trigger types from the design doc are not implemented.
- **Native mobile capture** — the UI renders on iOS/Android Expo but Go Live's capture loop is web-only. `expo-camera` / `expo-audio` integration is a separate effort.
- **Multi-device push** — `users.fcm_token` is a single column; a new device overwrites the previous token. Fine for a demo, not for production.
- **Smart glasses** — out of scope per the original plan §13.3.
- **Privacy / quiet-hours UI in Settings** — backend is fully working and triage enforces both correctly; the Settings surface to create / list / delete zones is not wired. W10 flagged this.
- **PII redaction, dark mode, Kubernetes** — also per the original plan §13.3.

---

## References

- [`docs/thirdeye_v2_plan.md`](docs/thirdeye_v2_plan.md) — full design spec (schema, API contracts, phase breakdown).
- [`docs/functional_plan.md`](docs/functional_plan.md) — branch-specific hardening history and the flow-by-flow status table.
- [`docs/description.txt`](docs/description.txt) — one-page product summary.

Reference codebases used during porting (not checked into this repo — both gitignored):

- `ThirdEye/` (feature/multi-camera branch) — surveillance system; source of the vision / reasoning / command agent prompts and the WebSocket manager.
- `recall-ai/` (main branch) — personal memory system; source of the capture pipeline, hybrid search, RRF fusion ranker, NER service, and the browser capture hooks.
