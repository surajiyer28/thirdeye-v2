"""LangGraph triage graph — five-node pipeline that classifies every incoming
capture into Tier 1 / 2 / 3 and determines the pipeline routing decision.

Implements the full triage flow from Section 7.2 of the plan document:

  ContextGateNode      → privacy/quiet-hours check + task-match force-Tier-1
  DedupNode            → Redis hash-based dedup window
  TriageClassifierNode → scoring heuristics → Tier 2 vs Tier 3
  SpecificityCheckNode → action-item specificity gate
  RouteNode            → maps tier → routing_decision

State type: TriageState from backend/shared/app_state.py (Section 6.8)
"""
from __future__ import annotations

import hashlib
import json
import logging
import math
from datetime import datetime, timezone
from typing import Any

from langgraph.graph import END, StateGraph

from backend.shared.app_state import TriageState
from backend.shared.redis_client import get_redis

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Scoring weights for TriageClassifierNode (Section 7.2)
# ---------------------------------------------------------------------------
_TIER2_THRESHOLD = 4   # overridden at runtime from settings if available

_SCORE_WEIGHTS = {
    "named_entity":        3,
    "decision_commitment": 3,
    "question_followup":   2,
    "scene_change":        2,
    "location_change":     2,
    "user_attention":      1,
}
_SENSITIVITY_PENALTY = -10   # forces Tier 3 immediately


# ---------------------------------------------------------------------------
# Helper: Redis dedup cache key is per user (Section 6.1)
# ---------------------------------------------------------------------------

def _dedup_key(user_id: str) -> str:
    return f"dedup_cache:{user_id}"


def _alert_cooldown_key(task_id: str) -> str:
    return f"alert_cooldown:{task_id}"


def _content_hash(raw_content: dict[str, Any]) -> str:
    """Stable SHA-256 hash of raw_content for dedup identification."""
    serialised = json.dumps(raw_content, sort_keys=True, default=str)
    return hashlib.sha256(serialised.encode()).hexdigest()


# ---------------------------------------------------------------------------
# Node 1: ContextGateNode
# ---------------------------------------------------------------------------

async def context_gate_node(state: TriageState) -> TriageState:
    """
    Check three conditions:
      1. Does this content match an active monitoring task? → force Tier 1
      2. Is the user in a privacy zone? → Tier 3, discard
      3. Is it quiet hours? → Tier 3, discard
    """
    updated = dict(state)
    updated["privacy_blocked"] = False
    updated["task_match"] = False
    updated["tier_reasons"] = []

    redis = get_redis()
    user_id = state["user_id"]

    # -- Check active monitoring tasks --
    # monitoring_router stores tasks in Redis as a dict keyed by task_id,
    # not a list. Convert to a list of task dicts via .values() before
    # filtering by status.
    try:
        raw_tasks = await redis.get(f"monitoring_tasks:{user_id}")
        if raw_tasks:
            parsed = json.loads(raw_tasks)
            if isinstance(parsed, dict):
                tasks: list[dict] = list(parsed.values())
            elif isinstance(parsed, list):
                tasks = parsed
            else:
                tasks = []
            active_tasks = [t for t in tasks if t.get("status") == "active"]
            if active_tasks:
                updated["task_match"] = True
                updated["tier_reasons"].append("active_monitoring_task_matched")
                logger.debug(
                    "Triage: task match found for user %s — forcing Tier 1", user_id
                )
    except Exception as e:
        logger.warning("Triage ContextGate: could not read monitoring tasks: %s", e)

    # -- Check privacy zone via GPS in raw_content --
    try:
        raw = state.get("raw_content", {})
        gps_lat = raw.get("gps_lat")
        gps_lng = raw.get("gps_lng")

        if gps_lat is not None and gps_lng is not None:
            raw_zones = await redis.get(f"privacy_zones:{user_id}")
            if raw_zones:
                zones: list[dict] = json.loads(raw_zones)
                for zone in zones:
                    if _in_privacy_zone(gps_lat, gps_lng, zone):
                        updated["privacy_blocked"] = True
                        updated["tier_reasons"].append("privacy_zone")
                        logger.debug(
                            "Triage: user %s in privacy zone '%s'",
                            user_id,
                            zone.get("name", "?"),
                        )
                        break
    except Exception as e:
        logger.warning("Triage ContextGate: privacy zone check failed: %s", e)

    # -- Check quiet hours --
    try:
        raw_qh = await redis.get(f"quiet_hours:{user_id}")
        if raw_qh and not updated.get("privacy_blocked"):
            qh: dict = json.loads(raw_qh)
            if qh.get("enabled") and _is_quiet_hours(qh):
                updated["privacy_blocked"] = True
                updated["tier_reasons"].append("quiet_hours")
                logger.debug("Triage: quiet hours active for user %s", user_id)
    except Exception as e:
        logger.warning("Triage ContextGate: quiet hours check failed: %s", e)

    return updated  # type: ignore[return-value]


def _in_privacy_zone(lat: float, lng: float, zone: dict) -> bool:
    """Haversine distance check — returns True if point is within zone radius."""
    R = 6_371_000.0  # Earth radius in metres
    z_lat = zone.get("gps_lat", 0.0)
    z_lng = zone.get("gps_lng", 0.0)
    r_m = zone.get("radius_metres", 50.0)

    dlat = math.radians(lat - z_lat)
    dlng = math.radians(lng - z_lng)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(z_lat))
        * math.cos(math.radians(lat))
        * math.sin(dlng / 2) ** 2
    )
    dist_m = 2 * R * math.asin(math.sqrt(a))
    return dist_m <= r_m


def _is_quiet_hours(qh: dict) -> bool:
    """Return True if current time falls within quiet hours window."""
    try:
        now = datetime.now(timezone.utc)
        # qh.start / qh.end are "HH:MM" strings (UTC)
        start_h, start_m = [int(x) for x in qh["start"].split(":")]
        end_h, end_m = [int(x) for x in qh["end"].split(":")]

        start_min = start_h * 60 + start_m
        end_min = end_h * 60 + end_m
        now_min = now.hour * 60 + now.minute

        if start_min <= end_min:
            return start_min <= now_min <= end_min
        # Spans midnight
        return now_min >= start_min or now_min <= end_min
    except Exception:
        return False


# ---------------------------------------------------------------------------
# Node 2: DedupNode
# ---------------------------------------------------------------------------

async def dedup_node(state: TriageState) -> TriageState:
    """
    Compute a content hash and compare against the rolling dedup window in Redis.
    Uses exact hash matching for Phase 2 (semantic dedup after transcript is
    available happens at pipeline completion time).
    """
    updated = dict(state)
    updated["is_duplicate"] = False
    updated["similar_memory_id"] = None

    user_id = state["user_id"]
    content_hash = _content_hash(state["raw_content"])

    try:
        redis = get_redis()
        key = _dedup_key(user_id)
        raw_cache = await redis.get(key)
        cache: list[dict] = json.loads(raw_cache) if raw_cache else []

        # Check if hash is already in the dedup window
        for entry in cache:
            if entry.get("hash") == content_hash:
                updated["is_duplicate"] = True
                updated["similar_memory_id"] = entry.get("memory_id")
                updated.setdefault("tier_reasons", []).append("duplicate_hash")
                logger.debug(
                    "Triage: duplicate detected for user %s (hash %s…)",
                    user_id,
                    content_hash[:12],
                )
                return updated  # type: ignore[return-value]

        # Not a duplicate — add to cache (prepend, keep last 200 entries)
        new_entry = {
            "hash": content_hash,
            "memory_id": None,   # will be set after pipeline stores the memory
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        cache = [new_entry] + cache[:199]
        await redis.setex(key, 86_400, json.dumps(cache))  # 24 h TTL

    except Exception as e:
        logger.warning("Triage DedupNode: Redis error: %s", e)

    return updated  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Node 3: TriageClassifierNode
# ---------------------------------------------------------------------------

async def triage_classifier_node(state: TriageState) -> TriageState:
    """
    Score content against the Tier 2 criteria from Section 7.2.
    Operates on whatever text is available in raw_content (may be sparse for
    live-camera frames; for uploaded audio, transcript may not exist yet —
    defaults to metadata-only scoring in that case).
    """
    updated = dict(state)
    reasons: list[str] = list(updated.get("tier_reasons") or [])

    raw = state.get("raw_content", {})
    text = (
        raw.get("transcript", "")
        or raw.get("caption", "")
        or raw.get("text", "")
        or ""
    )
    text_lower = text.lower()
    content_type = raw.get("type", "")

    score = 0

    # Sensitivity check — immediate Tier 3
    _SENSITIVE_PATTERNS = [
        "password", "credit card", "ssn", "social security",
        "bank account", "private key", "secret",
    ]
    if any(p in text_lower for p in _SENSITIVE_PATTERNS):
        score += _SENSITIVITY_PENALTY
        reasons.append("sensitivity_detected")

    if score <= _SENSITIVITY_PENALTY:
        updated["tier"] = 3
        updated["tier_reasons"] = reasons
        return updated  # type: ignore[return-value]

    # Named entity check — run only if NER result available in raw_content
    entities = raw.get("entities") or []
    if entities:
        score += _SCORE_WEIGHTS["named_entity"]
        reasons.append("named_entity")

    # Decision / commitment signals in text
    _DECISION_PATTERNS = [
        "agreed", "decided", "will do", "committed", "deadline",
        "by end of", "i'll", "we'll", "action item", "follow up",
    ]
    if any(p in text_lower for p in _DECISION_PATTERNS):
        score += _SCORE_WEIGHTS["decision_commitment"]
        reasons.append("decision_commitment")

    # Question implying follow-up
    if "?" in text and any(
        p in text_lower for p in ["when", "can you", "could you", "what about"]
    ):
        score += _SCORE_WEIGHTS["question_followup"]
        reasons.append("question_followup")

    # Scene change (provided by vision analysis)
    if raw.get("scene_changed") or raw.get("significant_change"):
        score += _SCORE_WEIGHTS["scene_change"]
        reasons.append("scene_change")

    # Location change
    if raw.get("location_changed"):
        score += _SCORE_WEIGHTS["location_change"]
        reasons.append("location_change")

    # User directed attention (wake word, manual trigger)
    if raw.get("user_triggered") or content_type in ("audio", "manual_upload"):
        score += _SCORE_WEIGHTS["user_attention"]
        reasons.append("user_attention")

    # For uploaded content without transcript yet, default to Tier 2 (process it)
    if not text and content_type in ("audio", "video", "image"):
        score = max(score, _TIER2_THRESHOLD)
        reasons.append("uploaded_content_default_tier2")

    if score >= _TIER2_THRESHOLD:
        updated["tier"] = 2
    else:
        updated["tier"] = 3

    updated["tier_reasons"] = reasons
    return updated  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Node 4: SpecificityCheckNode
# ---------------------------------------------------------------------------

async def specificity_check_node(state: TriageState) -> TriageState:
    """
    For content that would create an action_item entity, require >= 2 of:
      named owner, concrete action verb, time reference, deliverable.
    Fails check → downgrade to Tier 3.
    Only applied when tier == 2 and action_item detected in raw_content entities.
    """
    updated = dict(state)

    if state.get("tier") != 2:
        updated["specificity_passed"] = True
        return updated  # type: ignore[return-value]

    raw = state.get("raw_content", {})
    entities = raw.get("entities") or []
    has_action_item = any(e.get("type") == "action_item" for e in entities)

    if not has_action_item:
        updated["specificity_passed"] = True
        return updated  # type: ignore[return-value]

    # Evaluate specificity of the action item
    text = (
        raw.get("transcript", "")
        or raw.get("caption", "")
        or raw.get("text", "")
        or ""
    ).lower()

    criteria_met = 0

    # Named owner (person entity present)
    if any(e.get("type") == "person" for e in entities):
        criteria_met += 1

    # Concrete action verb
    _ACTION_VERBS = [
        "send", "submit", "complete", "review", "call", "email",
        "write", "prepare", "schedule", "book", "pay", "deliver",
    ]
    if any(v in text for v in _ACTION_VERBS):
        criteria_met += 1

    # Time reference
    _TIME_PATTERNS = [
        "by", "before", "on monday", "on tuesday", "on wednesday",
        "on thursday", "on friday", "tomorrow", "next week", "eod",
        "end of day", "asap", "today",
    ]
    if any(p in text for p in _TIME_PATTERNS):
        criteria_met += 1

    # Concrete deliverable (noun following action verb)
    _DELIVERABLE_PATTERNS = [
        "report", "document", "file", "email", "message", "proposal",
        "invoice", "contract", "presentation", "update",
    ]
    if any(p in text for p in _DELIVERABLE_PATTERNS):
        criteria_met += 1

    if criteria_met >= 2:
        updated["specificity_passed"] = True
    else:
        updated["specificity_passed"] = False
        updated["tier"] = 3
        reasons = list(updated.get("tier_reasons") or [])
        reasons.append("specificity_check_failed")
        updated["tier_reasons"] = reasons

    return updated  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Node 5: RouteNode
# ---------------------------------------------------------------------------

async def route_node(state: TriageState) -> TriageState:
    """
    Map tier → routing_decision and pipeline_stages.

    Tier 1 (task match force) → full_pipeline
    Tier 2 (score >= threshold) → partial_pipeline
    Tier 3 (noise / duplicate / privacy) → minimal_footprint or discard
    """
    updated = dict(state)

    # Privacy/quiet-hours override → discard immediately
    if state.get("privacy_blocked"):
        updated["routing_decision"] = "discard"
        updated["pipeline_stages"] = []
        return updated  # type: ignore[return-value]

    # Duplicate → discard (merge handled by caller if similar_memory_id set)
    if state.get("is_duplicate"):
        updated["routing_decision"] = "discard"
        updated["pipeline_stages"] = []
        return updated  # type: ignore[return-value]

    tier = state.get("tier", 3)
    capabilities = state.get("source_capabilities", {})

    if tier == 1 or state.get("task_match"):
        updated["routing_decision"] = "full_pipeline"
        stages = []
        if capabilities.get("has_audio", True):
            stages.append("whisper")
        if capabilities.get("has_video", True):
            stages.append("vision")
        stages += ["embedding", "ner", "summarise", "geocode"]
        updated["pipeline_stages"] = stages

    elif tier == 2:
        updated["routing_decision"] = "partial_pipeline"
        stages = []
        if capabilities.get("has_audio", True):
            stages.append("whisper")
        stages += ["embedding", "summarise"]
        updated["pipeline_stages"] = stages

    else:  # Tier 3
        updated["routing_decision"] = "minimal_footprint"
        updated["pipeline_stages"] = ["timeline_entry"]

    return updated  # type: ignore[return-value]


# ---------------------------------------------------------------------------
# Conditional edge — skip classifier if gate already decided
# ---------------------------------------------------------------------------

def _gate_condition(state: TriageState) -> str:
    """After ContextGateNode: if privacy blocked, jump straight to RouteNode."""
    if state.get("privacy_blocked"):
        return "route"
    return "dedup"


def _dedup_condition(state: TriageState) -> str:
    """After DedupNode: if duplicate, skip classification and route directly."""
    if state.get("is_duplicate"):
        return "route"
    return "classify"


# ---------------------------------------------------------------------------
# Build the compiled graph (called once at import time)
# ---------------------------------------------------------------------------

def _build_graph() -> Any:
    graph = StateGraph(TriageState)

    graph.add_node("context_gate", context_gate_node)
    graph.add_node("dedup", dedup_node)
    graph.add_node("classify", triage_classifier_node)
    graph.add_node("specificity", specificity_check_node)
    graph.add_node("route", route_node)

    graph.set_entry_point("context_gate")

    graph.add_conditional_edges(
        "context_gate",
        _gate_condition,
        {"dedup": "dedup", "route": "route"},
    )
    graph.add_conditional_edges(
        "dedup",
        _dedup_condition,
        {"classify": "classify", "route": "route"},
    )
    graph.add_edge("classify", "specificity")
    graph.add_edge("specificity", "route")
    graph.add_edge("route", END)

    return graph.compile()


triage_graph = _build_graph()


async def run_triage(
    session_id: str,
    user_id: str,
    source_id: str,
    source_capabilities: dict,
    raw_content: dict,
) -> TriageState:
    """
    Public entry point. Build initial TriageState and invoke the graph.
    Returns the final state with tier, routing_decision, and pipeline_stages set.
    """
    initial_state: TriageState = {
        "session_id": session_id,
        "user_id": user_id,
        "source_id": source_id,
        "source_capabilities": source_capabilities,  # type: ignore[typeddict-item]
        "raw_content": raw_content,
    }

    result = await triage_graph.ainvoke(initial_state)
    return result
