# Third Eye — Product Requirements & Technical Plan
**Version:** 2.0  
**Status:** Active Development  
**Codename:** Third Eye V2  
**Prepared for:** Claude Code / Cursor — agent-driven development  

---

## How to Use This Document

This document is the single source of truth for building Third Eye V2. It is written for AI coding agents (Claude Code, Cursor) and human developers working sequentially across sessions. Every section contains enough detail to resume work without prior context. When starting a new session, read the relevant phase section, the architecture section, and the code reuse map before writing any code.

**Two source repositories are referenced throughout:**
- `ThirdEye/` — the `feature/multi-camera` branch of the ThirdEye repository
- `RecallAI/` — the `main` branch of the RecallAI repository

Both repositories are available locally. All references are to actual file paths within those repos.

---

## Table of Contents

1. Product Vision
2. Architecture Overview
3. Technology Stack & Dependencies
4. Repository Code Reuse Map
5. Database Schema
6. State Schema (LangGraph)
7. Service Specifications
8. API Contract
9. Frontend Specification
10. Infrastructure & Deployment
11. Phase Execution Plan
12. Environment Variables Reference
13. Known Issues & Migration Notes

---

# 1. Product Vision

## 1.1 What Third Eye Is

Third Eye is an AI-powered ambient intelligence platform. It connects cameras, microphones, and wearable devices to a unified AI backend that does three things simultaneously:

1. **Passively captures** everything the user sees and hears, storing only what is meaningful
2. **Actively monitors** for user-defined conditions across all connected cameras and alerts when they are met
3. **Answers questions** about what is happening right now or what happened in the past, in natural language, in real time

The product is aimed at users who want both a smart surveillance system for their physical spaces and a personal memory augmentation layer for their daily life. These are the same user and the same system — all captured content flows into a single unified memory store.

## 1.2 Core Interaction Model

```
┌────────────────────────────────────────────────────────────┐
│  User presses START                                        │
│                                                            │
│  Three layers activate simultaneously:                     │
│                                                            │
│  Layer 1 — PASSIVE CAPTURE (always on)                     │
│    All connected sources feeding triage agent              │
│    Meaningful content stored in unified memory             │
│                                                            │
│  Layer 2 — BACKGROUND MONITORING (always on)               │
│    Pre-defined tasks watching all cameras in scope         │
│    Alerts fire independently of conversation state         │
│                                                            │
│  Layer 3 — LIVE CONVERSATION (on-demand)                   │
│    Wake word or button tap activates response              │
│    Sees phone/glasses as primary, all cameras as context   │
│    Answers grounded in current stream + memory store       │
└────────────────────────────────────────────────────────────┘
```

## 1.3 Primary Screen & Navigation

When the app opens, the user lands on the **Chat tab**. A persistent **Go Live** button is visible on this screen. Tapping it starts all three layers. The conversation switch (wake word or button) controls whether Layer 3 responds.

---

# 2. Architecture Overview

## 2.1 System Architecture Diagram

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        FRONTEND — React Native + Expo                        │
│           iOS · Android · Web (single codebase, platform nav shells)         │
│                                                                              │
│  MobileShell (tab bar)          WebShell (sidebar)                           │
│  Chat · Live · Timeline         Chat · Live · Timeline                       │
│  Alerts · Monitor · Settings    Alerts · Monitor · Analytics · Settings      │
└──────────────────────────────────────┬──────────────────────────────────────┘
                                       │ HTTPS + WSS
                                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         API GATEWAY SERVICE                                  │
│                    Single entry point — routes all traffic                   │
│                    JWT validation at gateway layer                            │
│                    Proxies REST to services, upgrades WS connections         │
└──────┬──────────────┬─────────────┬──────────────┬──────────────┬───────────┘
       │              │             │              │              │
       ▼              ▼             ▼              ▼              ▼
┌──────────┐  ┌──────────────┐ ┌──────────┐ ┌──────────────┐ ┌──────────────┐
│  AUTH    │  │   CAPTURE    │ │ MONITOR  │ │ CONVERSATION │ │    MEMORY    │
│ SERVICE  │  │   SERVICE    │ │ SERVICE  │ │   SERVICE    │ │   SERVICE    │
│          │  │              │ │          │ │              │ │              │
│ JWT      │  │ Passive      │ │ LangGraph│ │ Gemini Live  │ │ Hybrid       │
│ signup   │  │ capture +    │ │ monitoring│ │ streaming    │ │ search       │
│ login    │  │ triage +     │ │ agents   │ │ + memory     │ │ RAG          │
│ verify   │  │ pipeline     │ │ alerting │ │ context      │ │ storage      │
└──────────┘  └──────────────┘ └──────────┘ └──────────────┘ └──────────────┘
                                                                      │
┌─────────────────────────────────────────────────────────────────────┴───────┐
│                         NOTIFICATION SERVICE                                 │
│              Push (Firebase FCM) + Email (Resend) delivery                  │
└─────────────────────────────────────────────────────────────────────────────┘
                                       │
                    ┌──────────────────┼──────────────────┐
                    ▼                  ▼                  ▼
             PostgreSQL            ChromaDB             Redis
             (persistent           (vector              (shared state
              storage +             embeddings)          + pub/sub
              knowledge                                  + dedup cache
              graph +                                    + conversation
              temporal idx)                               history)
```

## 2.2 Monolith-First Strategy

**Build as a monolith with microservices-ready module boundaries.** Each service is a self-contained Python module within a single FastAPI application. Service communication uses direct function calls during monolith phase. When extracted into separate services, communication switches to Redis Streams with no logic changes required.

### Directory Structure

```
thirdeye-v2/
├── backend/
│   ├── main.py                    # FastAPI app, mounts all routers
│   ├── config.py                  # Pydantic settings
│   ├── database.py                # Async SQLAlchemy engine + session
│   ├── alembic/                   # Migrations (from RecallAI)
│   │
│   ├── services/
│   │   ├── auth/                  # JWT, signup, email verify
│   │   ├── capture/               # Passive capture + triage + pipeline
│   │   ├── monitoring/            # LangGraph monitoring agents
│   │   ├── conversation/          # Gemini Live + memory-grounded answers
│   │   ├── memory/                # Hybrid search, storage, retrieval
│   │   └── notification/          # Push + email delivery
│   │
│   ├── agents/                    # LangGraph graph definitions
│   │   ├── triage_graph.py        # Tier classification + dedup
│   │   ├── capture_graph.py       # Pipeline routing
│   │   ├── monitoring_graph.py    # Task monitoring subgraphs
│   │   └── conversation_graph.py  # Live conversation flow
│   │
│   ├── models/                    # SQLAlchemy models (unified schema)
│   ├── schemas/                   # Pydantic request/response schemas
│   └── shared/                    # Redis client, ChromaDB client, utilities
│
├── frontend/
│   ├── app/                       # Expo Router file-based routing
│   ├── components/                # Shared components
│   ├── contexts/                  # ThemeContext, AuthContext, LiveContext
│   ├── hooks/                     # useChat, useMonitoring, useLive, etc.
│   ├── navigation/                # WebShell, MobileShell
│   └── lib/                       # api.ts, types.ts, constants.ts
│
├── docker-compose.yml             # Local dev: postgres, chromadb, redis, backend, frontend
└── docker-compose.prod.yml        # GCP Cloud Run production config
```

## 2.3 LangGraph Orchestration Model

LangGraph orchestrates logic **within each service module**. It is not used across services. Each service has its own graph with its own state. The shared AppState in Redis is the contract between services.

```
Each service module contains:
  service/
    graph.py        — LangGraph StateGraph definition
    nodes.py        — Individual node functions
    state.py        — TypedDict state for this graph
    router.py       — FastAPI routes that invoke the graph
```

---

# 3. Technology Stack & Dependencies

## 3.1 Backend Dependencies

```toml
# requirements.txt for Third Eye V2 backend

# Framework
fastapi>=0.115.0
uvicorn[standard]>=0.30.0
python-multipart>=0.0.9

# Database
sqlalchemy[asyncio]>=2.0.30
alembic>=1.13.0
asyncpg>=0.29.0
psycopg2-binary>=2.9.9

# Redis
redis[hiredis]>=5.0.0

# Vector store
chromadb>=0.5.0

# LangGraph + LangChain
langgraph>=0.2.0
langchain>=0.3.0
langchain-anthropic>=0.2.0
langchain-google-genai>=2.0.0

# AI APIs
anthropic>=0.40.0
google-genai>=0.8.0          # NEW unified SDK — replaces google-generativeai
openai>=1.40.0               # Whisper STT

# Vision + Video
opencv-python-headless>=4.10.0
pillow>=10.4.0
numpy>=1.26.0
ffmpeg-python>=0.2.0

# NER + Entity
spacy>=3.7.0                 # python -m spacy download en_core_web_trf
rapidfuzz>=3.9.0

# Auth
PyJWT>=2.9.0                 # Replaces python-jose (security issues)
passlib[bcrypt]>=1.7.4
email-validator>=2.2.0

# Email
resend>=2.0.0

# Notifications
firebase-admin>=6.5.0

# Geocoding
geopy>=2.4.0

# Utilities
pydantic-settings>=2.4.0
python-dotenv>=1.0.0
loguru>=0.7.2
tenacity>=9.0.0
httpx>=0.27.0
aiofiles>=23.2.0
```

**Critical dependency notes for coding agents:**
- Use `google-genai` (NOT `google-generativeai`) — different package, different import path (`from google import genai`)
- Use `PyJWT` (NOT `python-jose`) — import as `import jwt`
- LangGraph state must use `TypedDict` with `Annotated` fields for reducers
- All DB sessions must be async (`AsyncSession`) — no synchronous SQLAlchemy anywhere
- Alembic migrations are required for all schema changes — never use `Base.metadata.create_all()`

## 3.2 Frontend Dependencies

```json
{
  "dependencies": {
    "expo": "~54.0.0",
    "expo-router": "~6.0.0",
    "expo-av": "~16.0.0",
    "expo-camera": "~17.0.0",
    "expo-location": "~19.0.0",
    "expo-notifications": "~0.32.0",
    "expo-document-picker": "~14.0.0",
    "expo-image-picker": "~17.0.0",
    "react-native": "0.81.5",
    "react-native-web": "^0.21.0",
    "@react-native-async-storage/async-storage": "2.2.0",
    "react-native-gesture-handler": "~2.28.0",
    "react-native-safe-area-context": "~5.6.0",
    "react-native-screens": "~4.16.0",
    "@expo/vector-icons": "^15.0.3"
  }
}
```

---

# 4. Repository Code Reuse Map

This section tells coding agents exactly what to copy, what to adapt, and what to write from scratch. Follow this precisely to avoid redundant work.

## 4.1 Copy Verbatim (zero or minimal changes)

| File in source repo | Destination in V2 | Notes |
|---|---|---|
| `RecallAI/recallai/app/services/retrieval/hybrid_search.py` | `backend/services/memory/hybrid_search.py` | Working, production-ready |
| `RecallAI/recallai/app/services/retrieval/fusion_ranker.py` | `backend/services/memory/fusion_ranker.py` | RRF implementation is correct |
| `RecallAI/recallai/app/services/storage/vector_store.py` | `backend/shared/vector_store.py` | ChromaDB upsert/search works |
| `RecallAI/recallai/app/services/storage/knowledge_graph.py` | `backend/shared/knowledge_graph.py` | Async SQLAlchemy traversal works |
| `RecallAI/recallai/app/services/storage/temporal_index.py` | `backend/shared/temporal_index.py` | Time range queries work |
| `RecallAI/recallai/app/services/processing/ner_service.py` | `backend/services/capture/ner_service.py` | spaCy + rapidfuzz entity linking works |
| `RecallAI/recallai/app/models/entity.py` | `backend/models/entity.py` | Keep as-is |
| `RecallAI/recallai/app/models/knowledge_graph.py` | `backend/models/knowledge_graph.py` | Keep as-is |
| `RecallAI/recallai/app/models/processing_queue.py` | `backend/models/processing_queue.py` | Job tracking works |
| `RecallAI/recallai/app/api/v1/endpoints/privacy.py` | `backend/services/capture/privacy_router.py` | Privacy zones, quiet hours, retention |
| `RecallAI/recallai/alembic/` | `backend/alembic/` | Copy entire alembic setup, update env.py for new schema |
| `RecallAI/mobile/hooks/useChat.ts` | `frontend/hooks/useChat.ts` | Works correctly |
| `RecallAI/mobile/hooks/useApi.ts` | `frontend/hooks/useApi.ts` | Generic API hook works |
| `RecallAI/mobile/components/ChatBubble.tsx` | `frontend/components/ChatBubble.tsx` | Restyle with ThirdEye theme |
| `RecallAI/mobile/components/CaptureStatusBadge.tsx` | `frontend/components/CaptureStatusBadge.tsx` | Update colors to ThirdEye theme |
| `RecallAI/mobile/app/(onboarding)/` | `frontend/app/(onboarding)/` | Copy both screens, update branding |
| `RecallAI/mobile/contexts/ThemeContext.tsx` | `frontend/contexts/ThemeContext.tsx` | Replace colors with ThirdEye palette (see Section 9) |

## 4.2 Adapt with Significant Changes

| File in source repo | Destination in V2 | What to change |
|---|---|---|
| `RecallAI/recallai/app/services/processing/pipeline.py` | `backend/services/capture/pipeline.py` | Add triage gate before pipeline entry. Add `source_capabilities` check to skip stages (e.g. skip Whisper if `has_audio=False`). Keep all existing stages. |
| `RecallAI/recallai/app/api/v1/endpoints/chat.py` | `backend/services/conversation/chat_router.py` | Move `_conversations` dict from in-memory to Redis with TTL and user-scoped keys. Add conversation history persistence. |
| `RecallAI/recallai/app/api/v1/endpoints/capture.py` | `backend/services/capture/capture_router.py` | Add source capability profile to session creation. Add `source_id` field. Wire triage gate. |
| `RecallAI/recallai/app/models/memory.py` | `backend/models/memory.py` | Add `source_id` (FK → sources), `tier` (int 1/2/3), `source_type` fields. |
| `RecallAI/recallai/app/models/capture_session.py` | `backend/models/capture_session.py` | Add `source_id` FK, `user_id` FK (auth). |
| `RecallAI/mobile/app/(tabs)/_layout.tsx` | `frontend/app/(tabs)/_layout.tsx` | Add new tabs: Live, Alerts, Monitor. Keep: Chat, Timeline, Capture. Remove: People, Tasks (merge into memory). |
| `RecallAI/mobile/app/(tabs)/capture.tsx` | `frontend/app/(tabs)/capture.tsx` | Add Go Live button (primary CTA). Add source management (add/remove cameras). |
| `RecallAI/mobile/lib/api.ts` | `frontend/lib/api.ts` | Add all new endpoints: monitoring tasks, live session, cameras, alerts, sources. |
| `ThirdEye/backend/agents/vision_agent.py` | `backend/agents/nodes/vision_node.py` | Refactor class into a LangGraph node function. Replace `genai` imports with `google.genai`. Keep all prompt engineering verbatim. Add `source_capabilities` parameter to skip analysis if `has_video=False`. |
| `ThirdEye/backend/agents/command_agent.py` | `backend/agents/nodes/command_node.py` | Refactor into LangGraph node. Keep Gemini prompt and task parsing logic. Add `parsed_task.subgraph` routing field. Add persistence classification (ephemeral vs persistent). |
| `ThirdEye/backend/agents/reasoning_agent.py` | `backend/agents/nodes/reasoning_node.py` | Fix: move `observation_history` from instance variable to LangGraph state (scoped per source + per task). Keep Claude prompt verbatim. Replace `claude-3-haiku-20240307` model string with `claude-haiku-4-5-20251001`. |
| `ThirdEye/backend/agents/context_agent.py` | `backend/agents/nodes/context_node.py` | Refactor into LangGraph node. Replace `all-MiniLM-L6-v2` embeddings with Google Multimodal Embedding 2 for consistency. |
| `ThirdEye/backend/services/camera_service.py` | `backend/services/capture/camera_service.py` | Add `source_capabilities` profile. Keep OpenCV logic. Add source registration to DB on initialize. |
| `ThirdEye/backend/services/email_service.py` | `backend/services/notification/email_service.py` | Keep Resend implementation. Update imports. Remove Brevo/Gmail alternatives (keep one). |
| `ThirdEye/backend/api/websocket.py` | `backend/shared/websocket_manager.py` | Keep ConnectionManager. Add `user_id` scoping to connections — broadcast only to connections belonging to the same user. |
| `ThirdEye/backend/auth/auth.py` | `backend/services/auth/auth.py` | Replace `python-jose` with `PyJWT`. Keep bcrypt. Keep token creation logic. |
| `ThirdEye/backend/auth/dependencies.py` | `backend/services/auth/dependencies.py` | Update JWT decode to use `PyJWT`. Switch to async DB session. |
| `ThirdEye/backend/database/models.py` | Merged into `backend/models/` | Bring Camera, Event, Detection, Alert, ContextPattern, SystemLog models. Add `user_id` FK to Camera. Merge with RecallAI models under unified schema. |
| `ThirdEye/frontend/src/services/websocket.ts` | `frontend/lib/websocket.ts` | Keep reconnect logic. Add auth token from AsyncStorage (not localStorage). Add user-scoped channel support. |

## 4.3 Write From Scratch

| Component | Location | What it does |
|---|---|---|
| LangGraph Triage Graph | `backend/agents/triage_graph.py` | Three-tier classification + Redis dedup check |
| LangGraph Monitoring Graph | `backend/agents/monitoring_graph.py` | Task fan-out, per-source + merged observation history, alert decision |
| LangGraph Conversation Graph | `backend/agents/conversation_graph.py` | Gemini Live stream handler + memory context injection |
| Source Model | `backend/models/source.py` | Source capability profiles for all input types |
| Monitoring Task Model | `backend/models/monitoring_task.py` | Persistent and ephemeral task storage |
| Alert Model (unified) | `backend/models/alert.py` | Unified alert across monitoring + proactive notifications |
| App State Schema | `backend/shared/app_state.py` | Redis state schema as Python TypedDicts |
| Redis Client | `backend/shared/redis_client.py` | Async Redis client, state read/write helpers |
| Session Manager | `backend/services/auth/session_manager.py` | Active session tracking in Redis |
| Live Session Router | `backend/services/conversation/live_router.py` | WebSocket endpoint for Gemini Live stream |
| Monitoring Router | `backend/services/monitoring/monitoring_router.py` | CRUD for monitoring tasks + status |
| Gateway Router | `backend/main.py` | Mount all service routers, JWT middleware |
| WebShell | `frontend/navigation/WebShell.tsx` | Sidebar navigation for web platform |
| MobileShell | `frontend/navigation/MobileShell.tsx` | Already exists as RecallAI tab layout — extend |
| Live Screen | `frontend/app/(tabs)/live.tsx` | Camera grid + real-time analysis feed |
| Monitor Screen | `frontend/app/(tabs)/monitor.tsx` | Monitoring task management |
| Alerts Screen | `frontend/app/(tabs)/alerts.tsx` | Alert feed with acknowledge |
| Analytics Screen | `frontend/app/analytics.tsx` | Web-only, stats and charts |
| useLive hook | `frontend/hooks/useLive.ts` | WebSocket live feed + Gemini Live session |
| useMonitoring hook | `frontend/hooks/useMonitoring.ts` | Task CRUD + status updates |
| useAlerts hook | `frontend/hooks/useAlerts.ts` | Alert feed + acknowledge |

---

# 5. Database Schema

All tables use async SQLAlchemy with Alembic migrations. UUIDs for all primary keys except legacy integer PKs noted explicitly.

## 5.1 Schema Diagram

```
users ──────────────────────────────────────────────────────────┐
  id (uuid, PK)                                                  │
  email (unique)                                                 │FK
  hashed_password                                               │
  full_name                                                      ▼
  is_active, is_verified                              sources ──────────────────
  verification_token, verification_token_expires        id (uuid, PK)
  created_at, last_login                                user_id (FK → users)
                                                        name
                                                        source_type
                                                          (phone|ip_camera|
                                                           webcam|smart_glasses)
                                                        stream_url (nullable)
                                                        capabilities (JSON)
                                                          {has_audio, has_video,
                                                           is_mobile, is_wearable,
                                                           pov, fixed_location}
                                                        is_active
                                                        created_at

capture_sessions ─────────────────────────────────────────────────
  id (uuid, PK)
  user_id (FK → users)
  source_id (FK → sources)
  status (recording|processing|stored|failed)
  trigger (vad|manual_upload|live_camera)
  started_at, ended_at
  place_name
  gps_lat, gps_lng
  source_device

memories ──────────────────────────────────────────────────────────
  id (uuid, PK)
  session_id (FK → capture_sessions)
  user_id (FK → users)
  source_id (FK → sources)
  tier (int: 1|2|3)
  transcript (text, nullable)
  summary (text, nullable)
  image_refs (JSON, nullable)
  duration_sec (int, nullable)
  noise_level (quiet|moderate|loud)
  capture_trigger
  source_type
  created_at

entities ──────────────────────────────────────────────────────────
  id (uuid, PK)
  memory_id (FK → memories, CASCADE)
  type (person|place|object|date|action_item)
  value (text)
  resolved_id (nullable, self-ref for dedup)

entity_relationships ──────────────────────────────────────────────
  id (uuid, PK)
  source_entity_id (FK → entities, CASCADE)
  target_entity_id (FK → entities, CASCADE)
  relationship_type (mentioned_by|discussed_at|met_at|assigned_to)
  memory_id (FK → memories, CASCADE)
  created_at

monitoring_tasks ──────────────────────────────────────────────────
  id (uuid, PK)
  user_id (FK → users)
  raw_command (text)
  parsed_task (JSON)
    {task_type, target, query_type, requires_baseline,
     baseline_description, expected_change,
     confidence_config: {single_source_threshold,
                         cross_source_threshold,
                         activity_threshold},
     subgraph, alert_config: {cooldown_seconds, severity,
                               delivery, message_template}}
  scope (JSON: {type: all|specific|conditional, source_ids: []})
  is_persistent (bool)
  status (active|paused|completed|triggered)
  alert_cooldown_seconds
  last_alerted_at (nullable)
  trigger_count
  created_at
  expires_at (nullable, for ephemeral tasks)

alerts ────────────────────────────────────────────────────────────
  id (uuid, PK)
  user_id (FK → users)
  task_id (FK → monitoring_tasks, nullable — null for proactive)
  source_id (FK → sources, nullable)
  severity (CRITICAL|WARNING|INFO)
  title (text)
  message (text)
  frame_url (nullable)
  frame_base64 (nullable)
  detected_objects (JSON array)
  is_read (bool)
  is_dismissed (bool)
  acknowledged_at (nullable)
  created_at

processing_queue_jobs ─────────────────────────────────────────────
  id (uuid, PK)
  session_id (FK → capture_sessions)
  job_type (whisper|embedding|ner|summarise|triage)
  status (pending|in_flight|done|failed)
  payload_path (text)
  retry_count (int, default 0)
  last_attempted (nullable)
  created_at

privacy_zones ─────────────────────────────────────────────────────
  id (uuid, PK)
  user_id (FK → users)
  name
  gps_lat, gps_lng
  radius_metres (default 50)

notifications ─────────────────────────────────────────────────────
  id (uuid, PK)
  user_id (FK → users)
  trigger_event (location_change|capture_complete|calendar_overlap)
  message (text)
  memory_ids (JSON array)
  is_read (bool)
  created_at

system_logs ───────────────────────────────────────────────────────
  id (uuid, PK)
  timestamp
  log_level
  component
  message
  log_metadata (JSON)
```

## 5.2 Indexes Required

```sql
-- Performance critical indexes
CREATE INDEX ix_memories_user_id ON memories(user_id);
CREATE INDEX ix_memories_created_at ON memories(created_at);
CREATE INDEX ix_memories_source_id ON memories(source_id);
CREATE INDEX ix_capture_sessions_user_id ON capture_sessions(user_id);
CREATE INDEX ix_capture_sessions_started_at ON capture_sessions(started_at);
CREATE INDEX ix_entities_memory_id ON entities(memory_id);
CREATE INDEX ix_entities_type_value ON entities(type, value);
CREATE INDEX ix_entity_rel_source ON entity_relationships(source_entity_id);
CREATE INDEX ix_entity_rel_target ON entity_relationships(target_entity_id);
CREATE INDEX ix_monitoring_tasks_user_id ON monitoring_tasks(user_id);
CREATE INDEX ix_monitoring_tasks_status ON monitoring_tasks(status);
CREATE INDEX ix_alerts_user_id ON alerts(user_id);
CREATE INDEX ix_alerts_created_at ON alerts(created_at);
CREATE INDEX ix_processing_queue_status ON processing_queue_jobs(status);
```

---

# 6. State Schema (LangGraph + Redis)

## 6.1 Redis Key Structure

All keys are namespaced by `user_id` to ensure isolation.

```
session:{user_id}               → AppSessionState (JSON)
sources:{user_id}               → list of SourceState (JSON)
monitoring_tasks:{user_id}      → list of MonitoringTaskState (JSON)
memory_context:{user_id}        → MemoryContextState (JSON, TTL 1h)
conversation:{user_id}          → ConversationState (JSON, TTL 24h)
stream:{source_id}              → StreamState (JSON, TTL 5min rolling)
dedup_cache:{user_id}           → list of recent embedding hashes (JSON, TTL 24h)
alert_cooldown:{task_id}        → timestamp of last alert (TTL = cooldown_seconds)
```

## 6.2 AppSessionState

```python
class AppSessionState(TypedDict):
    session_id: str               # UUID of current live session
    user_id: str
    started_at: str               # ISO datetime
    is_active: bool
    conversation_is_live: bool    # True when wake word / button active
    active_source_ids: list[str]  # Currently streaming source IDs
```

## 6.3 SourceState

```python
class SourceCapabilities(TypedDict):
    has_audio: bool
    has_video: bool
    is_mobile: bool
    is_wearable: bool
    pov: str                      # "first_person" | "fixed" | "unknown"
    fixed_location: dict | None   # {lat, lng} or None

class SourceState(TypedDict):
    source_id: str
    source_type: str              # phone|ip_camera|webcam|smart_glasses
    capabilities: SourceCapabilities
    status: str                   # active|paused|error
    last_frame_at: str | None
    last_analysis_at: str | None
```

## 6.4 StreamState (per source, short TTL)

```python
class StreamState(TypedDict):
    source_id: str
    last_frame_b64: str | None    # Base64 JPEG
    last_analysis: dict | None    # Latest vision agent output
    last_significant_at: str | None
    observation_history: list[dict]  # Last 10 analyses — scoped PER SOURCE
```

## 6.5 MonitoringTaskState

```python
class TaskObservationHistory(TypedDict):
    per_source: dict[str, list[dict]]   # source_id → last 10 observations
    merged: list[dict]                  # cross-source timeline (populated only for multi-source tasks)

class MonitoringTaskState(TypedDict):
    task_id: str
    user_id: str
    raw_command: str
    parsed_task: dict             # Full parsed_task as defined in Section 5.1
    scope: dict                   # {type, source_ids}
    is_persistent: bool
    status: str                   # active|paused|completed|triggered
    baseline_states: dict[str, dict]  # source_id → {state, established_at}
    observation_history: TaskObservationHistory
    alert_cooldown_seconds: int
    last_alerted_at: str | None
    trigger_count: int
```

## 6.6 MemoryContextState (shared read window)

```python
class MemoryContextState(TypedDict):
    recent_memories: list[dict]   # Last 20 memory summaries + IDs (lightweight)
    active_entities: list[dict]   # Entities seen in current session
    current_location: str | None  # Resolved place_name
    dedup_hashes: list[str]       # Recent embedding hash window for dedup
```

## 6.7 ConversationState (per user, persisted in Redis)

```python
class ConversationTurn(TypedDict):
    role: str                     # user|assistant
    content: str
    timestamp: str
    memory_ids_used: list[str]    # Which memories grounded this response

class ConversationState(TypedDict):
    conversation_id: str
    user_id: str
    history: list[ConversationTurn]   # Last 20 turns
    primary_source_id: str | None     # Phone/glasses being used for live
    last_active: str
```

## 6.8 Triage Node State (LangGraph internal)

```python
class TriageState(TypedDict):
    session_id: str
    user_id: str
    source_id: str
    source_capabilities: SourceCapabilities
    raw_content: dict             # {type: audio|video|image|frame, path/data}
    tier: int | None              # 1, 2, or 3 — set by triage node
    tier_reasons: list[str]       # Why this tier was assigned
    is_duplicate: bool            # Set by dedup node
    similar_memory_id: str | None # ID of existing similar memory if duplicate
    pipeline_stages: list[str]    # Which stages to run based on tier + capabilities
    routing_decision: str         # full_pipeline|partial_pipeline|discard
```

---

# 7. Service Specifications

## 7.1 Auth Service

**Source:** Adapted from `ThirdEye/backend/auth/`  
**Key changes:** Replace `python-jose` with `PyJWT`, switch to async DB session, add `user_id` to JWT payload.

### Endpoints
```
POST /api/v1/auth/signup          → create user, send verification email
POST /api/v1/auth/login           → verify credentials, return JWT
GET  /api/v1/auth/verify-email    → verify token, activate account
GET  /api/v1/auth/me              → current user info
POST /api/v1/auth/resend-verify   → resend verification email
POST /api/v1/auth/logout          → invalidate session in Redis
```

### JWT Implementation
```python
# Use PyJWT — NOT python-jose
import jwt

def create_access_token(user_id: str, email: str) -> str:
    payload = {
        "sub": user_id,
        "email": email,
        "exp": datetime.utcnow() + timedelta(hours=24)
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm="HS256")

def decode_token(token: str) -> dict:
    return jwt.decode(token, settings.SECRET_KEY, algorithms=["HS256"])
```

### Email Verification
Use Resend API (from `ThirdEye/backend/services/email_service.py`). Update verification URL to point to the deployed frontend URL from environment variable `FRONTEND_URL`.

---

## 7.2 Capture Service

**Source:** RecallAI pipeline + ThirdEye camera service + new triage graph  
**Key addition:** Triage gate before all pipeline entry points.

### Capture Flow Diagram

```
Input arrives (any source type)
        │
        ▼
┌───────────────────────────────────────────────┐
│  TRIAGE GRAPH (LangGraph)                     │
│                                               │
│  Node 1: ContextGateNode                      │
│    → Check active monitoring tasks            │
│    → If task match: force Tier 1, skip triage │
│    → Check privacy zone (GPS)                 │
│    → Check quiet hours                        │
│    → If privacy/quiet: Tier 3, discard        │
│                                               │
│  Node 2: DedupNode                            │
│    → Embed content hash                       │
│    → Check Redis dedup_cache:{user_id}        │
│    → If similarity > 0.92: mark duplicate     │
│    → If duplicate: merge or discard           │
│                                               │
│  Node 3: TriageClassifierNode                 │
│    → Score against Tier 2 criteria:           │
│      - Named entity detected? (+3)            │
│      - Decision/commitment? (+3)              │
│      - Question implies follow-up? (+2)       │
│      - Scene change significant? (+2)         │
│      - Location change? (+2)                  │
│      - User directed attention? (+1)          │
│      - Sensitivity detected? (-10, force T3)  │
│    → Score >= 4: Tier 2                       │
│    → Score < 4: Tier 3                        │
│                                               │
│  Node 4: SpecificityCheckNode (for tasks/notes│
│    → If content would create action_item:     │
│      needs >= 2 of: named owner, concrete     │
│      action verb, time reference, deliverable │
│    → Fails check: downgrade to Tier 3         │
│                                               │
│  Node 5: RouteNode                            │
│    → Tier 1: full_pipeline                    │
│    → Tier 2: partial_pipeline (no raw store)  │
│    → Tier 3: minimal_footprint or discard     │
└───────────────────────────────────────────────┘
        │
        ▼
┌───────────────────────────────────────────────┐
│  CAPTURE PIPELINE (adapted from RecallAI)     │
│                                               │
│  full_pipeline (Tier 1):                      │
│    Whisper STT (if has_audio)                 │
│    → Gemini vision (if has_video)             │
│    → Embedding (text + image)                 │
│    → NER + entity linking                     │
│    → Summarisation (Claude)                   │
│    → Metadata enrichment (geocoding)          │
│    → Store full memory object                 │
│                                               │
│  partial_pipeline (Tier 2):                   │
│    Whisper STT (if has_audio)                 │
│    → Embedding only                           │
│    → Summarisation (Claude, shorter prompt)   │
│    → Store summary + vectors only             │
│                                               │
│  minimal_footprint (Tier 3):                  │
│    Store single-line timeline entry           │
│    No embedding, no NER, no summarisation     │
└───────────────────────────────────────────────┘
```

### Source Capability Check

Before each pipeline stage, check source capabilities:
```python
# In pipeline.py
if capabilities["has_audio"] and audio_path:
    await run_whisper_stage(...)     # Skip if no audio

if capabilities["has_video"] and frame_data:
    await run_vision_stage(...)      # Skip if no video

# IP cameras without audio skip Whisper entirely
# Image uploads skip Whisper, run vision embedding directly
```

### Endpoints
```
POST /api/v1/capture/upload/audio    → multipart audio file
POST /api/v1/capture/upload/image    → multipart image(s)
POST /api/v1/capture/upload/video    → multipart video file
POST /api/v1/capture/record/start    → start live VAD session
POST /api/v1/capture/record/stop/{id}→ stop + submit audio
GET  /api/v1/capture/sessions        → list recent sessions
GET  /api/v1/capture/sessions/{id}   → session detail + job statuses

POST /api/v1/sources                 → register new source
GET  /api/v1/sources                 → list user's sources
PATCH /api/v1/sources/{id}           → update capabilities
DELETE /api/v1/sources/{id}          → remove source
POST /api/v1/sources/{id}/start      → start camera worker
POST /api/v1/sources/{id}/stop       → stop camera worker
```

---

## 7.3 Monitoring Service

**Source:** ThirdEye agents (adapted) + new LangGraph graph  
**Key fix:** Observation history is per-source AND per-task, not global.

### Monitoring Graph Diagram

```
MonitoringGraph (runs as background asyncio task per active task)
        │
        ├── Trigger: new frame available from any source in task scope
        │
        ▼
┌───────────────────────────────────────────────────────────────┐
│  MONITORING GRAPH                                             │
│                                                               │
│  Node: LoadTaskNode                                           │
│    → Read task from Redis monitoring_tasks:{user_id}         │
│    → Check task.status == active                             │
│    → Check alert cooldown: Redis alert_cooldown:{task_id}    │
│    → If cooldown active: skip this frame                     │
│                                                               │
│  Node: FrameDispatchNode                                      │
│    → Fan out to sources in task.scope                        │
│    → For each source: read StreamState from Redis            │
│    → Route to appropriate subgraph based on task_type        │
│                                                               │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  SUBGRAPH: object_detection_subgraph                   │  │
│  │    VisionNode → check detections for target object     │  │
│  │    → confidence >= single_source_threshold → alert     │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                               │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  SUBGRAPH: state_change_subgraph                       │  │
│  │    BaselineNode → establish or load baseline           │  │
│  │    VisionNode → analyze with baseline context          │  │
│  │    ReasoningNode (Claude) → temporal progression       │  │
│  │    → should_alert → AlertNode                          │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                               │
│  ┌────────────────────────────────────────────────────────┐  │
│  │  SUBGRAPH: cross_camera_subgraph                       │  │
│  │    MultiSourceNode → collect analysis from all sources │  │
│  │    MergeHistoryNode → build merged timeline            │  │
│  │    ReasoningNode (Claude) → cross-source confidence    │  │
│  │    DedupAlertNode → check cooldown across all sources  │  │
│  │    → should_alert → AlertNode                          │  │
│  └────────────────────────────────────────────────────────┘  │
│                                                               │
│  Node: AlertNode                                              │
│    → Create Alert record in DB                               │
│    → Write to Redis for WebSocket broadcast                  │
│    → Set alert_cooldown:{task_id} in Redis                   │
│    → Emit to NotificationService                             │
│    → Update task.last_alerted_at, task.trigger_count         │
│    → If task.is_persistent=False and task_type=one_shot:     │
│        set task.status = completed                           │
└───────────────────────────────────────────────────────────────┘
```

### Task Persistence Classification

The Command Agent must classify tasks as persistent or ephemeral. The UI **always** asks the user explicitly when a new task is created:

```
UI prompt: "Keep this task running after you stop the session?"
  → Yes: task.is_persistent = True (stored in DB, reloaded on Start)
  → No:  task.is_persistent = False (session-scoped, expires on stop)
```

The Command Agent also infers intent for the confirmation message:
- "Always alert me if..." → suggest persistent = True
- "Tell me when the package arrives" → suggest persistent = False, one_shot
- "Watch for my dog" → ambiguous → always ask user

### Vision Node (adapted from ThirdEye VisionAgent)

```python
# In backend/agents/nodes/vision_node.py
# Use google.genai (NOT google.generativeai)
from google import genai

client = genai.Client(api_key=settings.GEMINI_API_KEY)

async def vision_node(state: MonitoringState) -> MonitoringState:
    # Keep ThirdEye's prompt engineering verbatim
    # Add source capability check
    if not state["source_capabilities"]["has_video"]:
        return state  # No-op for audio-only sources
    
    # Build prompt with baseline if available
    # Returns: scene_description, detections, significance,
    #          query_match, query_confidence, baseline_established,
    #          current_state, changes_detected
    ...
```

### Reasoning Node (adapted from ThirdEye ReasoningAgent)

```python
# In backend/agents/nodes/reasoning_node.py
# KEY FIX: observation_history comes from state, not instance variable
# This is the critical bug fix from ThirdEye

async def reasoning_node(state: MonitoringState) -> MonitoringState:
    task_id = state["task_id"]
    source_id = state["source_id"]
    
    # Get per-source history from state (not from self.observation_history)
    per_source_history = state["observation_history"]["per_source"].get(source_id, [])
    
    # For cross-camera tasks, also use merged history
    if state["is_cross_camera"]:
        merged_history = state["observation_history"]["merged"]
    
    # Call Claude — keep prompt verbatim from ThirdEye reasoning_agent.py
    # Update model string to current: "claude-haiku-4-5-20251001"
    ...
```

### Endpoints
```
GET  /api/v1/monitoring/tasks              → list user's tasks
POST /api/v1/monitoring/tasks              → create task (NL command)
GET  /api/v1/monitoring/tasks/{id}         → task detail + status
PATCH /api/v1/monitoring/tasks/{id}        → update (pause/resume/persist)
DELETE /api/v1/monitoring/tasks/{id}       → delete task
POST /api/v1/monitoring/tasks/{id}/stop    → stop task

WS /ws/monitoring                          → real-time task status updates
```

---

## 7.4 Conversation Service

**Source:** Written fresh — neither repo has Gemini Live  
**Depends on:** Memory Service (hybrid search), RecallAI chat endpoint (adapted)

### Two Conversation Modes

**Mode A — Gemini Live (real-time streaming):**  
Used when system is active (Go Live pressed) and conversation switch is on.
- Opens persistent WebSocket to Gemini Live API
- Streams audio from phone/glasses microphone
- Optionally streams video frames from primary source
- On each response: query memory service for relevant context, inject into Gemini's context
- Returns: audio response + text transcript + memory citations

**Mode B — Text Chat (async):**  
Used when system is not live, or user types a query.  
Identical to RecallAI's `chat.py` endpoint — adapted with Redis conversation history.

### Gemini Live Integration

```python
# In backend/services/conversation/live_session.py
from google import genai
from google.genai import types

async def start_live_session(user_id: str, primary_source_id: str):
    client = genai.Client(api_key=settings.GEMINI_API_KEY)
    
    # Gemini Live uses a different API from standard generate_content
    # Config for multimodal live session
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO", "TEXT"],
        system_instruction=build_system_instruction(user_id)
    )
    
    async with client.aio.live.connect(
        model="gemini-2.0-flash-live-001",
        config=config
    ) as session:
        # Bidirectional streaming loop
        # Inject memory context on each turn
        ...
```

**System instruction for Gemini Live:**  
Build dynamically per user, injected at session start:
```
You are Third Eye, an ambient intelligence assistant.
You have access to the user's memory — things they have seen, heard, and experienced.
When answering, ground your responses in their actual memories when relevant.
Current time: {time}
Current location: {place_name}
Active monitoring tasks: {task_summaries}
Recent memories (last 2 hours): {memory_summaries}
```

### Memory Context Injection

On every Gemini Live turn where a query is detected:
1. Extract query intent from the user's last utterance
2. Run hybrid search (memory service) with that query
3. Prepend top-3 retrieved memories as context to Gemini's next turn
4. Include source citations in response

### Conversation History in Redis

```python
# In backend/services/conversation/history.py
# CRITICAL: NOT in-memory dict — Redis with TTL + user scoping

async def get_history(user_id: str, conversation_id: str) -> list[dict]:
    key = f"conversation:{user_id}:{conversation_id}"
    raw = await redis.get(key)
    return json.loads(raw) if raw else []

async def append_turn(user_id: str, conversation_id: str, turn: dict):
    key = f"conversation:{user_id}:{conversation_id}"
    history = await get_history(user_id, conversation_id)
    history.append(turn)
    history = history[-20:]  # Keep last 20 turns
    await redis.setex(key, 86400, json.dumps(history))  # 24h TTL
```

### Endpoints
```
WS  /ws/live                            → Gemini Live WebSocket stream
POST /api/v1/chat                       → Text chat (async mode)
GET  /api/v1/chat/history/{conv_id}     → Conversation history
DELETE /api/v1/chat/history/{conv_id}   → Clear conversation
```

### WebSocket Message Protocol (Live)

```
Client → Server:
  {type: "audio_chunk", data: base64_audio, source_id: str}
  {type: "video_frame", data: base64_jpeg, source_id: str}
  {type: "text_query", text: str}
  {type: "switch_on"}   → activate conversation responses
  {type: "switch_off"}  → mute conversation responses

Server → Client:
  {type: "audio_response", data: base64_audio, transcript: str}
  {type: "text_response", text: str, sources: [memory_ids]}
  {type: "memory_cited", memory_id: str, snippet: str}
  {type: "session_state", is_live: bool, primary_source_id: str}
```

---

## 7.5 Memory Service

**Source:** RecallAI retrieval stack — use verbatim  
**Key additions:** User scoping on all queries, source_type filter

### Endpoints
```
GET  /api/v1/memories                   → list memories (paginated, filterable)
GET  /api/v1/memories/{id}              → memory detail
DELETE /api/v1/memories/{id}            → delete + vectors
GET  /api/v1/timeline                   → chronological view by date
GET  /api/v1/timeline/stats             → memory count stats
GET  /api/v1/search?q=                  → direct search (for UI search bar)
```

All hybrid_search calls must include `user_id` filter to scope to the current user's memories. ChromaDB collections should be namespaced per user or filtered by `user_id` metadata field.

---

## 7.6 Notification Service

**Source:** ThirdEye email service (Resend) + Firebase FCM (new)

### Delivery Flow

```
Alert generated (by Monitoring Service or Proactive Agent)
        │
        ▼
NotificationService.dispatch(alert, user_id)
        │
        ├──► Email via Resend (always, if alert.severity >= WARNING)
        │      Template: HTML email with frame image inline (if available)
        │      Source: ThirdEye/backend/services/email_service.py (adapted)
        │
        └──► Push via Firebase FCM
               FCM token stored per user in users table
               Payload: {title, body, data: {alert_id, type}}
```

### Alert Email Template

Reuse ThirdEye's HTML email template from `ThirdEye/backend/services/email_service.py`. Update branding to "Third Eye". Keep the inline image CID attachment pattern which works correctly with Resend.

### Endpoints
```
GET  /api/v1/alerts                     → list alerts (paginated)
GET  /api/v1/alerts/unread-count        → unread count for badge
POST /api/v1/alerts/{id}/acknowledge    → mark read
POST /api/v1/alerts/{id}/dismiss        → dismiss
DELETE /api/v1/alerts/clear-all         → clear all

POST /api/v1/notifications/{id}/dismiss → dismiss proactive notification
GET  /api/v1/notifications              → list proactive notifications
```

---

## 7.7 Proactive Notification Agent

**Source:** RecallAI proactive agent design — needs implementation  
**Note:** The RecallAI reference doc describes this well but it was not fully implemented in code. Build from the design spec.

### Trigger Events

```python
# Triggered by:
# 1. new_capture_complete — fired after pipeline.py marks session.status = "stored"
# 2. location_change — fired when GPS update differs significantly from last known
# 3. calendar_overlap — detected during metadata enrichment if calendar API connected

async def evaluate_proactive_triggers(user_id: str, trigger_event: str, context: dict):
    # 1. Check for upcoming action items due in 24h
    action_items = await get_pending_action_items(user_id, within_hours=24)
    
    # 2. Check if current location connects to past memories with open items
    if context.get("place_name"):
        location_memories = await get_memories_for_location(user_id, context["place_name"])
    
    # 3. Run vector similarity between new capture and unresolved threads
    if trigger_event == "new_capture_complete":
        similar = await hybrid_search(user_id, context["summary"], ...)
    
    # Generate notification string with Claude if any conditions met
    # Batch multiple triggers into single notification
    # Dispatch via NotificationService
```

---

# 8. API Contract

## 8.1 Authentication

All endpoints (except auth endpoints) require `Authorization: Bearer <JWT>` header. WebSocket endpoints accept `?token=<JWT>` query parameter.

## 8.2 Full Endpoint List

```
AUTH SERVICE
  POST   /api/v1/auth/signup
  POST   /api/v1/auth/login
  GET    /api/v1/auth/verify-email?token=
  GET    /api/v1/auth/me
  POST   /api/v1/auth/resend-verify
  POST   /api/v1/auth/logout

SOURCES (cameras, phone, glasses)
  GET    /api/v1/sources
  POST   /api/v1/sources
  PATCH  /api/v1/sources/{id}
  DELETE /api/v1/sources/{id}
  POST   /api/v1/sources/{id}/start
  POST   /api/v1/sources/{id}/stop

CAPTURE
  POST   /api/v1/capture/upload/audio
  POST   /api/v1/capture/upload/image
  POST   /api/v1/capture/upload/video
  POST   /api/v1/capture/record/start
  POST   /api/v1/capture/record/stop/{id}
  GET    /api/v1/capture/sessions
  GET    /api/v1/capture/sessions/{id}

MONITORING
  GET    /api/v1/monitoring/tasks
  POST   /api/v1/monitoring/tasks
  GET    /api/v1/monitoring/tasks/{id}
  PATCH  /api/v1/monitoring/tasks/{id}
  DELETE /api/v1/monitoring/tasks/{id}
  POST   /api/v1/monitoring/tasks/{id}/stop

CONVERSATION
  POST   /api/v1/chat
  GET    /api/v1/chat/history/{conv_id}
  DELETE /api/v1/chat/history/{conv_id}

MEMORY
  GET    /api/v1/memories
  GET    /api/v1/memories/{id}
  DELETE /api/v1/memories/{id}
  GET    /api/v1/timeline
  GET    /api/v1/timeline/stats
  GET    /api/v1/search?q=

ALERTS & NOTIFICATIONS
  GET    /api/v1/alerts
  GET    /api/v1/alerts/unread-count
  POST   /api/v1/alerts/{id}/acknowledge
  POST   /api/v1/alerts/{id}/dismiss
  DELETE /api/v1/alerts/clear-all
  GET    /api/v1/notifications
  POST   /api/v1/notifications/{id}/dismiss

PRIVACY
  POST   /api/v1/privacy/zones
  GET    /api/v1/privacy/zones
  DELETE /api/v1/privacy/zones/{id}
  GET    /api/v1/privacy/quiet-hours
  POST   /api/v1/privacy/quiet-hours
  GET    /api/v1/privacy/retention
  POST   /api/v1/privacy/retention
  DELETE /api/v1/privacy/all-data

SYSTEM
  GET    /health
  GET    /api/v1/system/stats

WEBSOCKETS (all require ?token=JWT)
  WS     /ws/live                → Gemini Live bidirectional stream
  WS     /ws/feed                → Live frames + analysis from all cameras
  WS     /ws/alerts              → Real-time alert push
  WS     /ws/monitoring          → Task status updates
  WS     /ws/system              → System messages, command processing
```

---

# 9. Frontend Specification

## 9.1 Theme System

**Base:** ThirdEye web app color palette (light theme)  
**Implementation:** RecallAI's `ThemeContext` pattern — single `colors` object, no Tailwind

```typescript
// frontend/contexts/ThemeContext.tsx
// Extend RecallAI's ThemeContext with ThirdEye's color values

export const ThirdEyeColors = {
  // Backgrounds — from ThirdEye white/gray palette
  background:     "#FFFFFF",
  surface:        "#F9FAFB",       // gray-50
  surfaceLight:   "#F3F4F6",       // gray-100
  surfaceBorder:  "#E5E7EB",       // gray-200

  // Primary brand — ThirdEye blue
  primary:        "#2563EB",       // blue-600
  primaryHover:   "#1D4ED8",       // blue-700
  primaryLight:   "#EFF6FF",       // blue-50

  // Text
  text:           "#111827",       // gray-900
  textSecondary:  "#6B7280",       // gray-500
  textMuted:      "#9CA3AF",       // gray-400

  // Borders
  border:         "#E5E7EB",       // gray-200
  borderStrong:   "#D1D5DB",       // gray-300

  // Semantic — alert severity
  critical:       "#DC2626",       // red-600
  criticalBg:     "#FEF2F2",       // red-50
  criticalBorder: "#FECACA",       // red-200
  warning:        "#D97706",       // amber-600
  warningBg:      "#FFFBEB",       // amber-50
  info:           "#2563EB",       // blue-600
  infoBg:         "#EFF6FF",       // blue-50

  // Status
  success:        "#16A34A",       // green-600
  successBg:      "#F0FDF4",       // green-50
  error:          "#DC2626",
  
  // Live indicator
  live:           "#EF4444",       // red-500 pulsing dot
};
```

## 9.2 Navigation Structure

```
frontend/app/
  _layout.tsx                    → Root layout, platform detection
      if Platform.OS === 'web':  → render WebShell
      else:                      → render MobileShell (tab bar)

  (onboarding)/
    index.tsx                    → Welcome (from RecallAI, rebrand)
    permissions.tsx              → Permissions (from RecallAI, rebrand)

  (tabs)/                        → Tab screens (shared, used by both shells)
    _layout.tsx                  → MobileShell tab bar
    chat.tsx                     → PRIMARY SCREEN — Chat + Go Live button
    live.tsx                     → Camera grid + live feed
    timeline.tsx                 → Memory timeline (from RecallAI)
    monitor.tsx                  → Monitoring tasks
    alerts.tsx                   → Alert feed

  (web-only)/
    analytics.tsx                → Stats dashboard (web only)

  memory/[id].tsx                → Memory detail (from RecallAI)
  settings.tsx                   → Settings + privacy controls
```

### WebShell (web platform)

```
┌──────────────────────────────────────────────────────────────┐
│  ● Third Eye          [User avatar]                          │
├──────────┬───────────────────────────────────────────────────┤
│          │                                                    │
│  💬 Chat │              Main content area                    │
│  📷 Live │                                                    │
│  🕐 Timeline│           Renders the active tab screen        │
│  🔔 Alerts│             with full width                      │
│  👁 Monitor│                                                  │
│  📊 Analytics│                                               │
│  ⚙ Settings│                                                 │
│          │                                                    │
└──────────┴───────────────────────────────────────────────────┘
```

### MobileShell (iOS/Android)

```
┌──────────────────┐
│   Screen header  │
├──────────────────┤
│                  │
│  Active screen   │
│  content         │
│                  │
├──────────────────┤
│ 💬  📷  🕐  🔔  👁 │  ← Tab bar
└──────────────────┘
  Chat Live Time Alerts Monitor
```

## 9.3 Screen Specifications

### Chat Screen (Primary — `chat.tsx`)

This is the landing screen. Contains:

**Go Live button** — prominent, top area:
```
┌─────────────────────────────────────────┐
│  Third Eye           [Alerts badge] [⚙] │
├─────────────────────────────────────────┤
│                                         │
│  ┌─────────────────────────────────┐    │
│  │  ● GO LIVE          [●] Muted  │    │  ← pulsing red when active
│  │    3 sources · 2 tasks active   │    │
│  └─────────────────────────────────┘    │
│                                         │
│  [Chat messages / conversation]         │
│                                         │
│  [Type a question...]       [Send]      │
└─────────────────────────────────────────┘
```

- Go Live button toggles session on/off
- When live: shows source count + active task count, pulsing indicator
- Conversation switch button (microphone icon) toggles Gemini Live responses
- Chat area works in both live and non-live mode (text chat always available)
- Conversation starters shown when empty (reuse RecallAI's starter pills)

### Live Screen (`live.tsx`)

```
┌─────────────────────────────────────────┐
│  Live Feed              [+ Add Camera]  │
├─────────────────────────────────────────┤
│  ┌───────────┐  ┌───────────┐           │
│  │  CAM 1    │  │  CAM 2    │           │
│  │  [frame]  │  │  [frame]  │           │
│  │ ● Kitchen │  │ ● Front   │           │
│  └───────────┘  └───────────┘           │
│  ┌───────────┐  ┌───────────┐           │
│  │  + Add    │  │  📱 Phone │           │
│  │  Camera   │  │  [frame]  │           │
│  └───────────┘  └───────────┘           │
│                                         │
│  Scene Analysis ─────────────────────── │
│  12:34  CAM 1  Person detected (85%)    │
│  12:33  Phone  Walking, outdoor         │
└─────────────────────────────────────────┘
```

- Grid of all active sources (2 col mobile, 4 col web)
- Each tile: live frame (WebSocket), source name, status badge
- Scene analysis feed below grid (real-time, from `/ws/feed`)
- Add Camera modal: name, location, stream URL, source type, capability toggles

### Monitor Screen (`monitor.tsx`)

```
┌─────────────────────────────────────────┐
│  Monitoring Tasks        [+ New Task]   │
├─────────────────────────────────────────┤
│  ┌─────────────────────────────────┐    │
│  │  🔴 ACTIVE  Person at door      │    │
│  │  "Alert if someone at front     │    │
│  │   door camera"                  │    │
│  │  Scope: Front Door · Persistent │    │
│  │  Last triggered: 2h ago         │    │
│  │  [Pause]  [Edit]  [Delete]      │    │
│  └─────────────────────────────────┘    │
│  ┌─────────────────────────────────┐    │
│  │  🟡 WATCHING  Package delivery  │    │
│  │  "Tell me when package arrives" │    │
│  │  Scope: All · Session-only      │    │
│  │  Monitoring since: 10 min       │    │
│  └─────────────────────────────────┘    │
└─────────────────────────────────────────┘
```

New Task flow:
1. User types NL command in text field
2. Command sent to `POST /api/v1/monitoring/tasks`
3. Backend parses, returns confirmation + understanding
4. UI shows: "I'll watch for X. Keep this running next time?" → [Yes, keep] [No, this session only]
5. Task appears in list with status

### Alerts Screen (`alerts.tsx`)

Adapted from ThirdEye's `AlertsPage.tsx`. Key additions:
- Filter tabs: All / Critical / Warning / Info
- Each alert card: severity badge, title, message, source name, timestamp, detected objects, thumbnail if available
- Acknowledge button
- For monitoring alerts: link to the task that triggered it

### Timeline Screen (`timeline.tsx`)

Reuse RecallAI's timeline screen verbatim. Update branding/colors.

### Settings Screen (`settings.tsx`)

Combined from both repos:
- **Account** — email, name, logout
- **Sources** — manage registered cameras/devices (shortcut to sources list)
- **Monitoring** — shortcut to monitoring tasks
- **Privacy** — privacy zones (map view + list), quiet hours, retention policy, delete all data
- **Notifications** — push on/off, email on/off, per-severity toggles
- **About** — version, links

## 9.4 Shared Components

```
frontend/components/
  ui/
    Button.tsx              → Primary, secondary, danger variants
    Badge.tsx               → Severity badges (CRITICAL, WARNING, INFO, LIVE)
    Card.tsx                → Surface card with optional border highlight
    StatTile.tsx            → Number + label tile (from ThirdEye)
    SourceBadge.tsx         → Shows source type + active/inactive
    AlertCard.tsx           → Full alert card with frame thumbnail
    TaskCard.tsx            → Monitoring task card with status
    MemoryCard.tsx          → Memory summary card (from RecallAI)
    CameraFeed.tsx          → Live feed tile with base64 frame display
    CaptureStatusBadge.tsx  → Capturing/Paused/etc (from RecallAI, restyle)
    LiveIndicator.tsx       → Pulsing red dot for live state
  
  ChatBubble.tsx            → From RecallAI, restyle
  WebVideoElement.tsx       → From RecallAI, unchanged
```

---

# 10. Infrastructure & Deployment

## 10.1 Local Development (Docker Compose)

```yaml
# docker-compose.yml
version: '3.8'

services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: thirdeye
      POSTGRES_USER: thirdeye
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    ports: ["5432:5432"]
    volumes: [postgres_data:/var/lib/postgresql/data]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U thirdeye"]
      interval: 10s
      timeout: 5s
      retries: 5

  chromadb:
    image: chromadb/chroma:latest
    ports: ["8001:8000"]
    volumes: [chroma_data:/chroma/chroma]

  redis:
    image: redis:7-alpine
    ports: ["6379:6379"]
    command: redis-server --appendonly yes
    volumes: [redis_data:/data]
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]

  backend:
    build: ./backend
    ports: ["8080:8080"]
    environment:
      - DATABASE_URL=postgresql+asyncpg://thirdeye:${POSTGRES_PASSWORD}@postgres:5432/thirdeye
      - REDIS_URL=redis://redis:6379
      - CHROMA_HOST=chromadb
      - CHROMA_PORT=8000
      - GEMINI_API_KEY=${GEMINI_API_KEY}
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - OPENAI_API_KEY=${OPENAI_API_KEY}
      - SECRET_KEY=${SECRET_KEY}
      - RESEND_API_KEY=${RESEND_API_KEY}
      - FIREBASE_CREDENTIALS=${FIREBASE_CREDENTIALS}
      - FRONTEND_URL=${FRONTEND_URL}
    volumes: [./backend:/app, upload_data:/app/uploads]
    depends_on:
      postgres: {condition: service_healthy}
      redis: {condition: service_healthy}
    command: uvicorn main:app --host 0.0.0.0 --port 8080 --reload

  frontend:
    build: ./frontend
    ports: ["3000:3000"]
    environment:
      - EXPO_PUBLIC_API_URL=http://localhost:8080
      - EXPO_PUBLIC_WS_URL=ws://localhost:8080
    depends_on: [backend]
    command: npx expo start --web

volumes:
  postgres_data:
  chroma_data:
  redis_data:
  upload_data:
```

## 10.2 GCP Cloud Run Deployment

### Architecture on GCP

```
┌─────────────────────────────────────────────────────────────┐
│  GCP Project: thirdeye-v2                                   │
│                                                             │
│  Cloud Run                                                  │
│    thirdeye-backend    → Backend FastAPI app                │
│    thirdeye-frontend   → Expo web build (static or SSR)     │
│                                                             │
│  Cloud SQL (PostgreSQL 16)                                  │
│    Instance: thirdeye-db                                    │
│    Database: thirdeye                                       │
│    Connection: Unix socket via Cloud SQL Auth Proxy         │
│                                                             │
│  Memorystore (Redis)                                        │
│    Instance: thirdeye-redis                                 │
│    Tier: Basic (M1 for production)                          │
│                                                             │
│  Cloud Storage                                              │
│    Bucket: thirdeye-chromadb (ChromaDB persistence)         │
│    Bucket: thirdeye-uploads  (temporary upload storage)     │
│                                                             │
│  Artifact Registry                                          │
│    Docker images: thirdeye-backend, thirdeye-frontend       │
│                                                             │
│  Secret Manager                                             │
│    All API keys and secrets                                 │
└─────────────────────────────────────────────────────────────┘
```

### Backend Dockerfile

```dockerfile
# backend/Dockerfile
FROM python:3.12-slim

WORKDIR /app

RUN apt-get update && apt-get install -y \
    libpq-dev gcc ffmpeg libsm6 libxext6 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN python -m spacy download en_core_web_trf

COPY . .

RUN alembic upgrade head

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
```

### Cloud Run Configuration

```yaml
# Backend Cloud Run service
apiVersion: serving.knative.dev/v1
kind: Service
metadata:
  name: thirdeye-backend
spec:
  template:
    metadata:
      annotations:
        run.googleapis.com/cloudsql-instances: PROJECT:REGION:thirdeye-db
    spec:
      containers:
        - image: REGION-docker.pkg.dev/PROJECT/thirdeye/backend:latest
          ports: [{containerPort: 8080}]
          env:
            - name: DATABASE_URL
              valueFrom:
                secretKeyRef: {name: database-url, key: latest}
          resources:
            limits:
              cpu: "2"
              memory: "4Gi"
      timeoutSeconds: 3600    # Long timeout for WebSocket connections
```

**Note on WebSockets and Cloud Run:** Cloud Run supports WebSockets. Set `--timeout=3600` to allow long-lived connections. Gemini Live sessions will maintain connection for the duration of a live session.

---

# 11. Phase Execution Plan

Each phase is designed to be given to Claude Code or Cursor as a complete, self-contained instruction set. Do not skip phases. Each phase ends with a working, testable state.

---

## Phase 1: Foundation (Backend Infrastructure)

**Goal:** Working FastAPI app with database, Redis, auth, and source management. No AI yet.

**Instructions for coding agent:**

1. Create `backend/` directory structure as defined in Section 2.2
2. Install dependencies from Section 3.1 requirements.txt
3. Copy Alembic setup from `RecallAI/recallai/alembic/` — update `env.py` to use new database URL from config
4. Create `backend/config.py` — Pydantic `BaseSettings` loading all env vars from Section 12
5. Create `backend/database.py` — async SQLAlchemy engine only (no sync engine). Pattern: `RecallAI/recallai/app/dependencies.py`
6. Create all database models in `backend/models/` — use exact schema from Section 5.1. Models: `user.py`, `source.py`, `memory.py`, `entity.py`, `knowledge_graph.py`, `capture_session.py`, `monitoring_task.py`, `alert.py`, `processing_queue.py`, `privacy_zone.py`, `notification.py`, `system_log.py`
7. Run `alembic revision --autogenerate -m "initial"` and `alembic upgrade head`
8. Create `backend/shared/redis_client.py` — async Redis client using `redis[hiredis]`. Helper functions: `get_state`, `set_state`, `delete_state` with user-scoped keys
9. Create `backend/shared/vector_store.py` — copy from `RecallAI/recallai/app/services/storage/vector_store.py`. Add `user_id` to metadata on `add_memory_vectors`. Add `user_id` filter to `search_similar`
10. Create auth service — `backend/services/auth/`. Use `PyJWT` (not python-jose). Copy logic from `ThirdEye/backend/auth/auth.py` and `ThirdEye/backend/auth/dependencies.py`. Replace jose imports. Use async DB session
11. Create sources router — `backend/services/capture/sources_router.py`. CRUD for sources with capability profiles
12. Create `backend/main.py` — mount all current routers, CORS, lifespan

**End state:** `docker compose up` starts all services. `POST /api/v1/auth/signup` and `POST /api/v1/auth/login` work. Sources can be registered.

---

## Phase 2: Capture Pipeline + Triage

**Goal:** Audio, image, and video uploads processed through triage gate into memory store.

**Instructions for coding agent:**

1. Copy `RecallAI/recallai/app/services/processing/pipeline.py` → `backend/services/capture/pipeline.py`. Modify: add `source_capabilities` parameter, add capability checks before each stage (skip Whisper if `has_audio=False`, skip vision if `has_video=False`), add `user_id` and `source_id` to all DB writes
2. Copy `RecallAI/recallai/app/services/processing/ner_service.py` → `backend/services/capture/ner_service.py` verbatim
3. Copy embedding service from RecallAI — create `backend/shared/embedding_service.py`. Keep Google Multimodal Embedding 2 via Vertex AI. Import from `google.cloud.aiplatform` (NOT `google.generativeai`)
4. Copy `RecallAI/recallai/app/services/retrieval/hybrid_search.py` → `backend/services/memory/hybrid_search.py`. Add `user_id` scoping to all three search channels
5. Copy `RecallAI/recallai/app/services/retrieval/fusion_ranker.py` → `backend/services/memory/fusion_ranker.py` verbatim
6. Create `backend/agents/triage_graph.py` — LangGraph graph implementing the triage flow from Section 7.2. Nodes: `ContextGateNode`, `DedupNode`, `TriageClassifierNode`, `SpecificityCheckNode`, `RouteNode`. State: `TriageState` from Section 6.8
7. Copy `RecallAI/recallai/app/api/v1/endpoints/capture.py` → `backend/services/capture/capture_router.py`. Add: triage gate invocation before pipeline, source_id in session creation, user_id from JWT
8. Copy `RecallAI/recallai/app/api/v1/endpoints/privacy.py` → `backend/services/capture/privacy_router.py`. Add `user_id` scoping
9. Create `backend/services/memory/memory_router.py` — memories CRUD + timeline + search endpoints from Section 8.2
10. Copy knowledge graph and temporal index from RecallAI verbatim into `backend/shared/`
11. Wire all routers into `backend/main.py`

**End state:** Upload an audio file → pipeline runs → memory stored in PostgreSQL + vectors in ChromaDB. Triage discards noise correctly. `/api/v1/memories` returns stored memories.

---

## Phase 3: Monitoring Service

**Goal:** NL commands parsed into tasks, camera workers running, alerts generated.

**Instructions for coding agent:**

1. Create `backend/shared/websocket_manager.py` — adapted from `ThirdEye/backend/api/websocket.py`. Add user_id scoping: connections keyed by `{user_id}:{channel_type}`. Broadcast only to connections for the same user_id
2. Create `backend/services/capture/camera_service.py` — copy from `ThirdEye/backend/services/camera_service.py`. Add source capability profile storage. Add source registration to DB on initialize
3. Create `backend/agents/nodes/vision_node.py` — adapted from `ThirdEye/backend/agents/vision_agent.py`. Replace `import google.generativeai as genai` with `from google import genai`. Keep all prompt engineering verbatim. Add `source_capabilities` check. Return type: dict with all fields Gemini returns
4. Create `backend/agents/nodes/command_node.py` — adapted from `ThirdEye/backend/agents/command_agent.py`. Add `parsed_task.subgraph` field to output. Add `is_persistent` classification. Replace genai import
5. Create `backend/agents/nodes/reasoning_node.py` — adapted from `ThirdEye/backend/agents/reasoning_agent.py`. CRITICAL: remove `self.observation_history` — history comes from LangGraph state only. Update model string to `claude-haiku-4-5-20251001`. Keep Claude prompt verbatim
6. Create `backend/agents/monitoring_graph.py` — LangGraph graph from Section 7.3. Implement three subgraphs: `object_detection_subgraph`, `state_change_subgraph`, `cross_camera_subgraph`. Implement per-source AND task-level merged observation history in state. Implement alert cooldown via Redis
7. Create `backend/services/monitoring/monitoring_router.py` — CRUD for tasks + WebSocket endpoint
8. Create background task runner — on `POST /api/v1/sources/{id}/start`, spawn asyncio task that captures frames and feeds monitoring graph. Pattern from `ThirdEye/backend/main.py` `_camera_worker` function but refactored as LangGraph invocation
9. Create `backend/services/notification/email_service.py` — adapted from `ThirdEye/backend/services/email_service.py`. Keep Resend implementation. Update branding
10. Create Firebase push notification client — `backend/services/notification/push_service.py`. Use `firebase-admin` SDK
11. Create `backend/services/notification/notification_router.py` — alerts CRUD endpoints
12. Wire into `backend/main.py`

**End state:** Add a camera, start it, type "alert me if you see a person" → Command Agent parses it → Monitoring graph runs → Alert generated when person detected → WebSocket push to frontend → Email sent.

---

## Phase 4: Conversation Service

**Goal:** Text chat working with memory retrieval. Gemini Live WebSocket working.

**Instructions for coding agent:**

1. Create `backend/services/conversation/answer_generator.py` — copy from RecallAI's `answer_generator.py`. Keep Claude prompt verbatim
2. Create `backend/services/conversation/query_parser.py` — copy from RecallAI verbatim
3. Create `backend/services/conversation/history.py` — Redis-backed conversation history (Section 7.4). NOT in-memory dict
4. Create `backend/services/conversation/chat_router.py` — adapted from `RecallAI/recallai/app/api/v1/endpoints/chat.py`. Replace `_conversations` dict with Redis history calls. Add `user_id` scoping to all hybrid search calls
5. Create `backend/services/conversation/live_session.py` — Gemini Live integration using `google.genai` new SDK. Implement `start_live_session` with system instruction injection. Implement memory context retrieval on each turn. Use model: `gemini-2.0-flash-live-001`
6. Create `backend/services/conversation/live_router.py` — WebSocket endpoint `/ws/live`. Implement message protocol from Section 7.4. Handle switch_on/switch_off. Handle audio_chunk, video_frame, text_query
7. Create `backend/agents/conversation_graph.py` — LangGraph graph: QueryParseNode → HybridSearchNode → ContextInjectionNode → AnswerNode
8. Wire into `backend/main.py`. Add `/ws/feed` WebSocket for live frame streaming

**End state:** Text chat returns memory-grounded answers. `/ws/live` accepts audio stream and returns Gemini Live responses with memory context.

---

## Phase 5: Frontend — Base + Auth + Chat

**Goal:** Expo app running on web and mobile. Auth works. Chat screen working.

**Instructions for coding agent:**

1. Create `frontend/` directory. Initialize with `npx create-expo-app frontend --template blank-typescript`
2. Install dependencies from Section 3.2
3. Copy `RecallAI/mobile/contexts/ThemeContext.tsx` → `frontend/contexts/ThemeContext.tsx`. Replace color values with `ThirdEyeColors` from Section 9.1
4. Create `frontend/lib/constants.ts` — spacing, font sizes. Copy from RecallAI
5. Create `frontend/lib/api.ts` — typed API client. Base URL from `EXPO_PUBLIC_API_URL` env var. Include all endpoints from Section 8.2. Copy existing endpoints from `RecallAI/mobile/lib/api.ts`, add new ones
6. Create `frontend/lib/types.ts` — TypeScript types for all API responses
7. Create `frontend/contexts/AuthContext.tsx` — JWT storage in AsyncStorage (not localStorage). Login, logout, token refresh
8. Copy `RecallAI/mobile/app/(onboarding)/` → `frontend/app/(onboarding)/`. Update app name to "Third Eye". Update colors
9. Create `frontend/navigation/WebShell.tsx` — sidebar navigation for web. Nav items: Chat, Live, Timeline, Alerts, Monitor, Analytics, Settings
10. Create `frontend/navigation/MobileShell.tsx` — adapted from `RecallAI/mobile/app/(tabs)/_layout.tsx`. Tabs: Chat, Live, Timeline, Alerts, Monitor
11. Create `frontend/app/_layout.tsx` — platform detection, route to appropriate shell
12. Copy `RecallAI/mobile/hooks/useChat.ts` → `frontend/hooks/useChat.ts` verbatim
13. Create `frontend/app/(tabs)/chat.tsx` — Chat screen with Go Live button (Section 9.3). Wire useChat hook for text mode. Go Live button state (not functional yet — just UI state)
14. Copy `RecallAI/mobile/components/ChatBubble.tsx` → `frontend/components/ChatBubble.tsx`. Restyle with ThirdEye colors
15. Create auth screens: `frontend/app/login.tsx`, `frontend/app/signup.tsx`, `frontend/app/verify-email.tsx`

**End state:** App opens on web and mobile. Auth flow works (signup → verify email → login). Chat tab shows, text queries return memory-grounded answers.

---

## Phase 6: Frontend — Live, Monitor, Alerts

**Goal:** All remaining screens working. Full system functional end-to-end.

**Instructions for coding agent:**

1. Create `frontend/lib/websocket.ts` — adapted from `ThirdEye/frontend/src/services/websocket.ts`. Replace localStorage with AsyncStorage for token. Add user-scoped channel support. Add reconnect logic (keep verbatim from ThirdEye)
2. Create `frontend/hooks/useLive.ts` — manages WebSocket connections to `/ws/feed` and `/ws/live`. Exposes: `frames` (Map of source_id → base64), `narrations`, `sessionState`, `startSession`, `stopSession`, `toggleConversation`
3. Create `frontend/hooks/useMonitoring.ts` — CRUD for monitoring tasks. Fetches task list, creates tasks, handles persistence confirmation modal
4. Create `frontend/hooks/useAlerts.ts` — alert feed subscription via `/ws/alerts`. Acknowledge, dismiss
5. Create `frontend/components/ui/CameraFeed.tsx` — renders base64 frame from WebSocket. Shows source name, status badge, last analysis timestamp
6. Create `frontend/components/ui/AlertCard.tsx` — alert card with severity badge, message, frame thumbnail, acknowledge button
7. Create `frontend/components/ui/TaskCard.tsx` — monitoring task card with status, scope, last triggered, pause/edit/delete actions
8. Create `frontend/app/(tabs)/live.tsx` — Live screen (Section 9.3). Camera grid using `CameraFeed` component. Scene analysis feed. Add camera modal
9. Create `frontend/app/(tabs)/monitor.tsx` — Monitor screen. Task list using `TaskCard`. New task input. Persistence confirmation modal
10. Create `frontend/app/(tabs)/alerts.tsx` — Alerts screen. Filter tabs. Alert list using `AlertCard`
11. Update `frontend/app/(tabs)/chat.tsx` — wire Go Live button to `useLive.startSession`. Show live state indicator. Wire conversation switch to `useLive.toggleConversation`
12. Copy `RecallAI/mobile/app/(tabs)/timeline.tsx` → `frontend/app/(tabs)/timeline.tsx`. Update colors
13. Copy `RecallAI/mobile/memory/[id].tsx` → `frontend/app/memory/[id].tsx`. Update colors
14. Create `frontend/app/settings.tsx` — Settings screen (Section 9.3)
15. Create `frontend/app/(web-only)/analytics.tsx` — Stats dashboard using StatTile components

**End state:** Full system working end-to-end. Press Go Live → cameras start → passive capture runs → monitoring tasks watch → chat responds with memory context → alerts fire and appear in real time.

---

## Phase 7: GCP Deployment

**Goal:** Backend running on Cloud Run. Frontend accessible via web.

**Instructions for coding agent:**

1. Create `backend/Dockerfile` — from Section 10.2
2. Create `docker-compose.prod.yml` — Cloud Run compatible config
3. Create `cloudbuild.yaml` — GCP Cloud Build pipeline: build Docker image → push to Artifact Registry → deploy to Cloud Run
4. Configure Cloud SQL: create PostgreSQL 16 instance `thirdeye-db`, create database `thirdeye`, create user
5. Configure Memorystore: create Redis instance `thirdeye-redis`
6. Configure Secrets in Secret Manager: all env vars from Section 12
7. Update `alembic.ini` and `database.py` to support Cloud SQL Unix socket connection (when `DATABASE_URL` starts with `/`)
8. Deploy backend: `gcloud run deploy thirdeye-backend --image ... --add-cloudsql-instances ...`
9. Build Expo web: `npx expo export --platform web` → deploy static build to Cloud Storage + CDN or Cloud Run
10. Set `FRONTEND_URL` env var to deployed frontend URL
11. Run Alembic migrations against Cloud SQL: `python -m alembic upgrade head`

---

# 12. Environment Variables Reference

```bash
# Database
DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/thirdeye
# For Cloud SQL: postgresql+asyncpg://user:pass@/thirdeye?host=/cloudsql/project:region:instance

# Redis
REDIS_URL=redis://localhost:6379

# ChromaDB
CHROMA_HOST=localhost
CHROMA_PORT=8001

# AI APIs
GEMINI_API_KEY=                  # Google AI Studio — for Gemini Flash + Gemini Live
ANTHROPIC_API_KEY=               # Anthropic — for Claude (reasoning + answers)
OPENAI_API_KEY=                  # OpenAI — for Whisper STT
GOOGLE_CLOUD_PROJECT=            # GCP project ID — for Vertex AI embeddings
GOOGLE_APPLICATION_CREDENTIALS= # Path to service account JSON (or use Workload Identity on GCP)

# Auth
SECRET_KEY=                      # 32+ char random string for JWT signing
ACCESS_TOKEN_EXPIRE_HOURS=24

# Email (Resend)
RESEND_API_KEY=
EMAIL_SENDER=noreply@thirdeye.app
FRONTEND_URL=http://localhost:3000  # Update for production

# Push Notifications (Firebase)
FIREBASE_CREDENTIALS=            # Path to Firebase service account JSON or JSON string

# App Config
APP_HOST=0.0.0.0
APP_PORT=8080
DEBUG=true                       # Set false in production
LOG_LEVEL=INFO

# Camera Config
CAMERA_FPS=0.033                 # 1 frame per 30 seconds (API quota friendly)
MAX_CAMERAS=4

# Alert Thresholds
CRITICAL_THRESHOLD=80
WARNING_THRESHOLD=50
IMMEDIATE_ALERT_THRESHOLD=60
ACTIVITY_DETECTION_THRESHOLD=40

# Triage Config
TRIAGE_TIER2_SCORE_THRESHOLD=4
DEDUP_SIMILARITY_THRESHOLD=0.92
DEDUP_WINDOW_HOURS=24
```

---

# 13. Known Issues & Migration Notes

## 13.1 Critical Issues Fixed in V2

**ThirdEye: Observation history is global (not per-source)**  
*Fix:* Observation history lives in LangGraph state, scoped per `source_id` per task. See Section 7.3 and `reasoning_node.py` spec.

**ThirdEye: Database integration is shallow and silently fails**  
*Fix:* All DB writes use async SQLAlchemy with proper error handling. Events and alerts are always written to DB.

**ThirdEye: Uses synchronous SQLAlchemy ORM**  
*Fix:* All database access is async using `AsyncSession`. No synchronous session anywhere in codebase.

**ThirdEye: Uses `python-jose` (security vulnerabilities)**  
*Fix:* Replace with `PyJWT>=2.9.0`. Import as `import jwt`. API is similar.

**ThirdEye: Uses `google-generativeai==0.3.1` (too old for Gemini Live)**  
*Fix:* Replace with `google-genai` (new unified SDK). Import: `from google import genai`. API is different — update all usages.

**RecallAI: Conversation history stored in-memory dict**  
*Fix:* Move to Redis with TTL and user-scoped keys. See `backend/services/conversation/history.py` spec in Section 7.4.

**RecallAI: No user authentication or multi-user support**  
*Fix:* All endpoints require JWT. All DB queries scoped by `user_id`. All Redis keys namespaced by `user_id`.

**RecallAI: No Alembic migration for existing tables**  
*Fix:* Generate initial migration from unified schema. All future changes via `alembic revision`.

**RecallAI: ChromaDB not namespaced per user**  
*Fix:* Add `user_id` to all ChromaDB metadata. Filter all searches by `user_id` in `where` clause.

**ThirdEye/RecallAI: Different embedding models (all-MiniLM-L6-v2 vs Google MME2)**  
*Fix:* Standardise on Google Multimodal Embedding 2 (1408-d) for all embeddings. ThirdEye's Context Agent used `all-MiniLM-L6-v2` — replace with MME2.

## 13.2 Dependency Conflicts to Watch

**`chromadb` and `google-genai` may pin conflicting versions of `protobuf`**  
Resolution: use `chromadb>=0.5.0` which relaxed protobuf constraints. If conflict: pin `protobuf>=4.25.0,<6.0.0`

**`spacy` model download required at build time**  
Add to Dockerfile: `RUN python -m spacy download en_core_web_trf`. Not in requirements.txt — it's a separate download command.

**`expo-av` is deprecated for audio recording in newer Expo SDK**  
If `expo-av` issues arise for audio recording, use `expo-audio` instead (available in Expo SDK 54+).

## 13.3 Future Scope (Do Not Build)

The following were explicitly deferred and should not be referenced or partially built:

- Smart glasses hardware integration (software architecture supports it)
- Gemma 4 / local model inference (vision model is abstracted for future swap)
- PII redaction pipeline
- Kubernetes deployment
- Neo4j knowledge graph (PostgreSQL junction tables are the current implementation)
- Speaker diarisation (pyannote.audio)
- Dark mode UI theme
- Calendar API integration (Google/Apple) — data model supports it, endpoints not required

---

*End of Third Eye V2 Plan Document*  
*Last updated: April 2026*  
*For questions or clarifications, all architectural decisions are documented in the conversation history that produced this document.*
