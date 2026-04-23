"""Redis state schemas for Third Eye V2.

All state objects are Python TypedDicts that are serialised to/from JSON
in Redis.  Every key is namespaced by user_id — see Section 6.1 of the
plan document for the full key structure.

Sections covered:
  6.2  AppSessionState
  6.3  SourceCapabilities, SourceState
  6.4  StreamState
  6.5  TaskObservationHistory, MonitoringTaskState
  6.6  MemoryContextState
  6.7  ConversationTurn, ConversationState
  6.8  TriageState  (LangGraph internal — used by triage_graph.py)
"""
from __future__ import annotations

from typing import Any

from typing_extensions import NotRequired, TypedDict

# ---------------------------------------------------------------------------
# Redis key constants (Section 6.1)
# ---------------------------------------------------------------------------
# All helpers that read/write these keys live in shared/redis_client.py.
# The constants here are for use by service modules so the key structure
# stays in one place.

KEY_SESSION = "session"                  # session:{user_id}
KEY_SOURCES = "sources"                  # sources:{user_id}
KEY_MONITORING_TASKS = "monitoring_tasks"  # monitoring_tasks:{user_id}
KEY_MEMORY_CONTEXT = "memory_context"    # memory_context:{user_id}
KEY_CONVERSATION = "conversation"        # conversation:{user_id}
KEY_STREAM = "stream"                    # stream:{source_id}  (not user-scoped)
KEY_DEDUP_CACHE = "dedup_cache"          # dedup_cache:{user_id}
KEY_ALERT_COOLDOWN = "alert_cooldown"    # alert_cooldown:{task_id}

# TTLs (seconds)
TTL_MEMORY_CONTEXT = 3_600      # 1 hour
TTL_CONVERSATION = 86_400       # 24 hours
TTL_STREAM = 300                # 5 minutes (rolling)
TTL_DEDUP_CACHE = 86_400        # 24 hours


# ---------------------------------------------------------------------------
# 6.3 — Source capability profile
# ---------------------------------------------------------------------------

class SourceCapabilities(TypedDict):
    has_audio: bool
    has_video: bool
    is_mobile: bool
    is_wearable: bool
    pov: str                        # "first_person" | "fixed" | "unknown"
    fixed_location: dict[str, float] | None   # {lat, lng} or None


class SourceState(TypedDict):
    source_id: str
    source_type: str                # phone|ip_camera|webcam|smart_glasses
    capabilities: SourceCapabilities
    status: str                     # active|paused|error
    last_frame_at: str | None
    last_analysis_at: str | None


# ---------------------------------------------------------------------------
# 6.2 — App session state (top-level, per user)
# ---------------------------------------------------------------------------

class AppSessionState(TypedDict):
    session_id: str                 # UUID of current live session
    user_id: str
    started_at: str                 # ISO datetime
    is_active: bool
    conversation_is_live: bool      # True when wake word / button active
    active_source_ids: list[str]    # Currently streaming source IDs


# ---------------------------------------------------------------------------
# 6.4 — Stream state (per source, short TTL)
# ---------------------------------------------------------------------------

class StreamState(TypedDict):
    source_id: str
    last_frame_b64: str | None      # Base64 JPEG
    last_analysis: dict[str, Any] | None    # Latest vision agent output
    last_significant_at: str | None
    observation_history: list[dict[str, Any]]   # Last 10 analyses — per source


# ---------------------------------------------------------------------------
# 6.5 — Monitoring task state
# ---------------------------------------------------------------------------

class TaskObservationHistory(TypedDict):
    per_source: dict[str, list[dict[str, Any]]]  # source_id → last 10 obs
    merged: list[dict[str, Any]]                 # cross-source timeline


class MonitoringTaskState(TypedDict):
    task_id: str
    user_id: str
    raw_command: str
    parsed_task: dict[str, Any]     # Full parsed_task as in Section 5.1
    scope: dict[str, Any]           # {type, source_ids}
    is_persistent: bool
    status: str                     # active|paused|completed|triggered
    baseline_states: dict[str, dict[str, Any]]  # source_id → {state, established_at}
    observation_history: TaskObservationHistory
    alert_cooldown_seconds: int
    last_alerted_at: str | None
    trigger_count: int


# ---------------------------------------------------------------------------
# 6.6 — Memory context state (shared read window, TTL 1 h)
# ---------------------------------------------------------------------------

class MemoryContextState(TypedDict):
    recent_memories: list[dict[str, Any]]   # Last 20 summaries + IDs (lightweight)
    active_entities: list[dict[str, Any]]   # Entities seen in current session
    current_location: str | None            # Resolved place_name
    dedup_hashes: list[str]                 # Recent embedding hashes for dedup


# ---------------------------------------------------------------------------
# 6.7 — Conversation state (per user, TTL 24 h)
# ---------------------------------------------------------------------------

class ConversationTurn(TypedDict):
    role: str                       # user|assistant
    content: str
    timestamp: str
    memory_ids_used: list[str]      # Which memories grounded this response


class ConversationState(TypedDict):
    conversation_id: str
    user_id: str
    history: list[ConversationTurn]  # Last 20 turns
    primary_source_id: str | None    # Phone/glasses used for live
    last_active: str


# ---------------------------------------------------------------------------
# 6.10 — Conversation graph state (LangGraph internal — conversation_graph.py)
# ---------------------------------------------------------------------------

class ConversationGraphState(TypedDict):
    user_id: str
    conversation_id: str
    query: str

    # Populated by QueryParseNode
    parsed_query: NotRequired[dict[str, Any]]

    # Populated by HybridSearchNode (raw hybrid_search hits after RRF)
    search_hits: NotRequired[list[dict[str, Any]]]

    # Populated by ContextInjectionNode (full memory dicts)
    memories: NotRequired[list[dict[str, Any]]]
    top_confidence: NotRequired[str]

    # Conversation history loaded from Redis
    history: NotRequired[list[dict[str, Any]]]

    # AnswerNode output
    answer: NotRequired[str]
    follow_ups: NotRequired[list[str]]
    source_memory_ids: NotRequired[list[str]]


# ---------------------------------------------------------------------------
# 6.9 — Monitoring graph state (LangGraph internal — monitoring_graph.py)
# ---------------------------------------------------------------------------

class MonitoringState(TypedDict):
    task_id: str
    user_id: str
    source_id: str
    source_capabilities: SourceCapabilities

    # Frame being analysed this cycle
    frame_b64: str | None

    # Loaded from Redis by LoadTaskNode
    task_state: NotRequired[MonitoringTaskState | None]

    # Populated by FrameDispatchNode / MultiSourceNode
    is_cross_camera: NotRequired[bool]

    # Observation history from Redis task state (used by nodes — NOT instance vars)
    observation_history: NotRequired[TaskObservationHistory]

    # Baseline (state_change_subgraph)
    baseline_state: NotRequired[str | None]          # serialised scene description

    # VisionNode output
    current_analysis: NotRequired[dict[str, Any] | None]

    # ReasoningNode output
    reasoning_result: NotRequired[dict[str, Any] | None]

    # AlertNode inputs
    should_alert: NotRequired[bool]
    alert_data: NotRequired[dict[str, Any] | None]

    # Flow control
    skip: NotRequired[bool]     # True when cooldown active or task paused/done


# ---------------------------------------------------------------------------
# 6.8 — Triage node state (LangGraph internal, not stored in Redis directly)
# ---------------------------------------------------------------------------

class TriageState(TypedDict):
    session_id: str
    user_id: str
    source_id: str
    source_capabilities: SourceCapabilities
    raw_content: dict[str, Any]     # {type: audio|video|image|frame, path/data}

    # Populated during graph execution
    tier: NotRequired[int | None]               # 1, 2, or 3
    tier_reasons: NotRequired[list[str]]        # Why this tier was assigned
    is_duplicate: NotRequired[bool]
    similar_memory_id: NotRequired[str | None]  # Existing similar memory if dup
    pipeline_stages: NotRequired[list[str]]     # Stages to run
    routing_decision: NotRequired[str]          # full_pipeline|partial_pipeline|discard

    # Intermediate signals used by classifier nodes
    privacy_blocked: NotRequired[bool]          # Set by ContextGateNode
    task_match: NotRequired[bool]               # Set by ContextGateNode (force Tier 1)
    specificity_passed: NotRequired[bool]       # Set by SpecificityCheckNode
