"""Monitoring Graph — LangGraph StateGraph that drives real-time alerting.

Mirrors the architecture described in Section 7.3 of docs/thirdeye_v2_plan.md.

Graph topology
--------------
Every frame cycle enters via `load_task_node`.  Based on the task's subgraph
field the flow is routed to one of three subgraphs:

  object_detection_subgraph  →  vision_node → alert_node (if confidence met)
  state_change_subgraph      →  baseline_node → vision_node → reasoning_node → alert_node
  cross_camera_subgraph      →  multi_source_node → merge_history_node
                                → reasoning_node → dedup_alert_node → alert_node

Nodes that set state["skip"] = True cause the graph to short-circuit to END.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Literal

from langgraph.graph import END, StateGraph
from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession

from backend.agents.nodes.reasoning_node import reasoning_node
from backend.agents.nodes.vision_node import vision_node
from backend.models.alert import Alert
from backend.models.monitoring_task import MonitoringTask
from backend.models.user import User
from backend.services.notification import email_service, push_service
from backend.shared.app_state import (
    KEY_ALERT_COOLDOWN,
    KEY_MONITORING_TASKS,
    KEY_STREAM,
    MonitoringState,
    MonitoringTaskState,
    StreamState,
    TaskObservationHistory,
    TTL_STREAM,
)
from backend.shared.redis_client import delete_state, get_redis, get_state, set_state
from backend.shared.websocket_manager import broadcast_alert


# ---------------------------------------------------------------------------
# Helper: get/set raw Redis key (not user-scoped) for cooldown + stream
# ---------------------------------------------------------------------------

async def _redis_get(key: str) -> str | None:
    redis = get_redis()
    return await redis.get(key)


async def _redis_setex(key: str, ttl: int, value: str) -> None:
    redis = get_redis()
    await redis.setex(key, ttl, value)


# ---------------------------------------------------------------------------
# Node: LoadTaskNode
# ---------------------------------------------------------------------------

async def load_task_node(state: MonitoringState) -> MonitoringState:
    """Load the task from Redis and check cooldown / active status."""
    task_id = state["task_id"]
    user_id = state["user_id"]

    # Read task from Redis monitoring_tasks:{user_id}:{task_id}
    raw_tasks: dict[str, Any] | None = await get_state(KEY_MONITORING_TASKS, user_id)
    task_data: MonitoringTaskState | None = None
    if raw_tasks and task_id in raw_tasks:
        task_data = raw_tasks[task_id]

    if not task_data:
        logger.debug("load_task_node: task {} not found in Redis — skip", task_id)
        return {**state, "skip": True}

    if task_data.get("status") != "active":
        return {**state, "skip": True, "task_state": task_data}

    # Check alert cooldown: alert_cooldown:{task_id}
    cooldown_raw = await _redis_get(f"{KEY_ALERT_COOLDOWN}:{task_id}")
    if cooldown_raw:
        return {**state, "skip": True, "task_state": task_data}

    return {
        **state,
        "skip": False,
        "task_state": task_data,
        "observation_history": task_data.get(
            "observation_history",
            {"per_source": {}, "merged": []},
        ),
        "baseline_state": (task_data.get("baseline_states") or {}).get(state["source_id"]),
    }


# ---------------------------------------------------------------------------
# Node: BaselineNode (state_change_subgraph only)
# ---------------------------------------------------------------------------

async def baseline_node(state: MonitoringState) -> MonitoringState:
    """Establish baseline if not already set; skip VisionNode+Reasoning until baseline ready."""
    if state.get("skip"):
        return state

    task_state = state.get("task_state") or {}
    parsed_task = task_state.get("parsed_task") or {}

    if not parsed_task.get("requires_baseline"):
        return state

    baseline = state.get("baseline_state")
    if baseline:
        # Baseline already established — proceed normally
        return state

    # No baseline yet: this frame will BE the baseline.
    # We'll run VisionNode but skip ReasoningNode and AlertNode for this frame.
    # After VisionNode runs, baseline_setter_node will capture the scene description.
    return {**state, "_establishing_baseline": True}


# ---------------------------------------------------------------------------
# Node: BaselineSetterNode — runs after VisionNode when establishing baseline
# ---------------------------------------------------------------------------

async def baseline_setter_node(state: MonitoringState) -> MonitoringState:
    """After VisionNode analyses the first frame, save it as baseline in Redis."""
    if state.get("skip") or not state.get("_establishing_baseline"):
        return state

    analysis = state.get("current_analysis") or {}
    baseline_description = analysis.get("scene_description", "")

    task_state = state.get("task_state") or {}
    task_id = state["task_id"]
    user_id = state["user_id"]
    source_id = state["source_id"]

    # Update Redis task state
    raw_tasks: dict[str, Any] | None = await get_state(KEY_MONITORING_TASKS, user_id)
    if raw_tasks and task_id in raw_tasks:
        baseline_states = raw_tasks[task_id].get("baseline_states") or {}
        baseline_states[source_id] = {
            "state": baseline_description,
            "established_at": datetime.now(timezone.utc).isoformat(),
        }
        raw_tasks[task_id]["baseline_states"] = baseline_states
        await set_state(KEY_MONITORING_TASKS, user_id, raw_tasks)

    logger.info("baseline_setter_node: baseline established for task={} source={}", task_id, source_id)
    # Skip alerting for this first frame
    return {**state, "skip": True, "baseline_state": baseline_description}


# ---------------------------------------------------------------------------
# Node: MultiSourceNode (cross_camera_subgraph)
# ---------------------------------------------------------------------------

async def multi_source_node(state: MonitoringState) -> MonitoringState:
    """Collect latest analysis from all sources in the task scope."""
    if state.get("skip"):
        return state

    task_state = state.get("task_state") or {}
    scope = task_state.get("scope") or {}
    source_ids: list[str] = scope.get("source_ids") or []

    multi_analyses: list[dict[str, Any]] = []
    redis = get_redis()

    for sid in source_ids:
        raw = await redis.get(f"{KEY_STREAM}:{sid}")
        if raw:
            try:
                stream: StreamState = json.loads(raw)
                last_analysis = stream.get("last_analysis")
                if last_analysis:
                    multi_analyses.append({**last_analysis, "source_id": sid})
            except Exception:
                pass

    return {**state, "_multi_analyses": multi_analyses, "is_cross_camera": True}


# ---------------------------------------------------------------------------
# Node: MergeHistoryNode (cross_camera_subgraph)
# ---------------------------------------------------------------------------

async def merge_history_node(state: MonitoringState) -> MonitoringState:
    """Build a merged cross-source observation timeline in state."""
    if state.get("skip"):
        return state

    multi_analyses: list[dict[str, Any]] = state.get("_multi_analyses") or []
    if not multi_analyses:
        return {**state, "skip": True}

    # Merge into current_analysis (use most-significant frame as primary)
    primary = max(multi_analyses, key=lambda a: a.get("significance", 0))

    # Merge per-source histories
    obs_history = state.get("observation_history") or {"per_source": {}, "merged": []}
    merged_new = sorted(
        [*obs_history.get("merged", []), *multi_analyses],
        key=lambda o: o.get("timestamp", ""),
    )[-20:]

    obs_history = {**obs_history, "merged": merged_new}

    return {**state, "current_analysis": primary, "observation_history": obs_history}


# ---------------------------------------------------------------------------
# Node: ObjectDetectionAlertPrepNode (object_detection_subgraph)
# ---------------------------------------------------------------------------

async def object_detection_alert_prep_node(state: MonitoringState) -> MonitoringState:
    """Populate should_alert + alert_data directly from VisionNode output.

    Object detection tasks never pass through reasoning_node — the vision
    analysis already contains query_match + query_confidence, so we build
    the alert payload here before handing off to alert_node.
    """
    if state.get("skip"):
        return state

    analysis = state.get("current_analysis") or {}
    task_state = state.get("task_state") or {}
    parsed_task = task_state.get("parsed_task") or {}
    target = parsed_task.get("target", "object")

    detections = analysis.get("detections") or []
    detected_labels = [d.get("label") for d in detections if d.get("label")]

    query_confidence = analysis.get("query_confidence", 0)
    try:
        confidence_int = int(round(float(query_confidence)))
    except (TypeError, ValueError):
        confidence_int = 0

    if detected_labels:
        msg = f"Detected {target}: {', '.join(detected_labels)}"
    else:
        msg = f"Detected {target}"

    alert_data: dict[str, Any] = {
        "should_alert": True,
        "confidence_percentage": confidence_int,
        "alert_message": msg,
        "reasoning": (
            f"Object detection match for target '{target}' at "
            f"{confidence_int}% confidence"
        ),
    }

    return {**state, "should_alert": True, "alert_data": alert_data}


# ---------------------------------------------------------------------------
# Node: DedupAlertNode (cross_camera_subgraph)
# ---------------------------------------------------------------------------

async def dedup_alert_node(state: MonitoringState) -> MonitoringState:
    """Check cross-source cooldown before allowing alert."""
    if state.get("skip") or not state.get("should_alert"):
        return state

    task_id = state["task_id"]
    cooldown_raw = await _redis_get(f"{KEY_ALERT_COOLDOWN}:{task_id}")
    if cooldown_raw:
        return {**state, "should_alert": False}
    return state


# ---------------------------------------------------------------------------
# Node: AlertNode
# ---------------------------------------------------------------------------

def _alert_to_dict(alert: Alert, user_id: str) -> dict[str, Any]:
    """Serialise an Alert row into the shape the frontend's `Alert` interface
    expects. All fields must be present (None is fine) so the live-push
    merge in useAlerts produces a complete, renderable object."""
    return {
        "id": alert.id,
        "user_id": user_id,
        "task_id": alert.task_id,
        "source_id": alert.source_id,
        "severity": alert.severity,
        "title": alert.title,
        "message": alert.message,
        "frame_url": alert.frame_url,
        "frame_base64": alert.frame_base64,
        "detected_objects": alert.detected_objects,
        "is_read": alert.is_read,
        "is_dismissed": alert.is_dismissed,
        "acknowledged_at": (
            alert.acknowledged_at.isoformat()
            if alert.acknowledged_at
            else None
        ),
        "created_at": alert.created_at.isoformat(),
    }


async def alert_node(state: MonitoringState, db: AsyncSession) -> MonitoringState:
    """Create Alert record, broadcast via WebSocket, set cooldown, update task."""
    if state.get("skip") or not state.get("should_alert"):
        return state

    task_id = state["task_id"]
    user_id = state["user_id"]
    source_id = state["source_id"]
    task_state = state.get("task_state") or {}
    parsed_task = task_state.get("parsed_task") or {}
    alert_cfg = parsed_task.get("alert_config") or {}
    reasoning = state.get("alert_data") or {}
    analysis = state.get("current_analysis") or {}

    severity = alert_cfg.get("severity", "WARNING")
    title = f"Alert: {parsed_task.get('target', 'Event detected')}"
    message = reasoning.get("alert_message") or analysis.get("scene_description", "Alert condition met")

    # 1. Persist to DB
    alert = Alert(
        user_id=user_id,
        task_id=task_id,
        source_id=source_id,
        severity=severity,
        title=title,
        message=message,
        frame_base64=state.get("frame_b64"),
        detected_objects=[d.get("label") for d in analysis.get("detections", []) if d.get("label")],
    )
    db.add(alert)
    await db.flush()   # Get ID without committing (caller commits)

    # 2. Broadcast via WebSocket. Send the full Alert shape (matching the
    # frontend's Alert interface) so useAlerts can render the thumbnail +
    # detected-objects chips live without a refetch.
    await broadcast_alert(user_id, _alert_to_dict(alert, user_id))

    # 2b. Dispatch out-of-band notifications (email + push).
    # Load the user row to get email + fcm_token. Failures here must NOT
    # break alert persistence, so each dispatch is wrapped in try/except.
    try:
        user = await db.get(User, user_id)
    except Exception as exc:
        logger.warning("alert_node: failed to load user {} for notifications: {}", user_id, exc)
        user = None

    if user is not None:
        confidence_pct = reasoning.get("confidence_percentage") if isinstance(reasoning, dict) else None
        detected_objects = [d.get("label") for d in analysis.get("detections", []) if d.get("label")]
        now_iso_for_email = datetime.now(timezone.utc).isoformat()

        try:
            await email_service.send_alert_email(
                recipient_email=user.email,
                severity=severity,
                title=title,
                message=message,
                timestamp=now_iso_for_email,
                source_id=source_id,
                confidence=confidence_pct,
                detected_objects=detected_objects or None,
                frame_base64=state.get("frame_b64"),
            )
        except Exception as exc:
            logger.warning("alert_node: email dispatch failed: {}", exc)

        try:
            await push_service.dispatch_push(
                fcm_token=user.fcm_token,
                alert_id=str(alert.id),
                severity=severity,
                title=title,
                message=message,
            )
        except Exception as exc:
            logger.warning("alert_node: push dispatch failed: {}", exc)

    # 3. Set cooldown in Redis
    cooldown_s = alert_cfg.get("cooldown_seconds", 60)
    await _redis_setex(f"{KEY_ALERT_COOLDOWN}:{task_id}", cooldown_s, "1")

    # 4. Update task in Redis
    now_iso = datetime.now(timezone.utc).isoformat()
    raw_tasks: dict[str, Any] | None = await get_state(KEY_MONITORING_TASKS, user_id)
    if raw_tasks and task_id in raw_tasks:
        raw_tasks[task_id]["last_alerted_at"] = now_iso
        raw_tasks[task_id]["trigger_count"] = raw_tasks[task_id].get("trigger_count", 0) + 1
        # Complete one-shot tasks
        if not task_state.get("is_persistent"):
            raw_tasks[task_id]["status"] = "completed"
        await set_state(KEY_MONITORING_TASKS, user_id, raw_tasks)

    logger.info("alert_node: alert {} fired for task={} source={}", alert.id, task_id, source_id)
    return {**state, "_alert_id": alert.id}


# ---------------------------------------------------------------------------
# Node: ObservationAppendNode — appended to all subgraph endings
# ---------------------------------------------------------------------------

async def observation_append_node(state: MonitoringState) -> MonitoringState:
    """Append the current analysis to per-source observation history in Redis."""
    if state.get("skip"):
        return state

    analysis = state.get("current_analysis")
    if not analysis:
        return state

    task_id = state["task_id"]
    user_id = state["user_id"]
    source_id = state["source_id"]

    raw_tasks: dict[str, Any] | None = await get_state(KEY_MONITORING_TASKS, user_id)
    if not raw_tasks or task_id not in raw_tasks:
        return state

    task_data = raw_tasks[task_id]
    obs_history: TaskObservationHistory = task_data.get(
        "observation_history", {"per_source": {}, "merged": []}
    )

    per_source = obs_history.get("per_source") or {}
    source_history = per_source.get(source_id, [])
    source_history = [*source_history, analysis][-10:]   # Keep last 10
    per_source[source_id] = source_history

    obs_history = {**obs_history, "per_source": per_source}
    task_data["observation_history"] = obs_history
    raw_tasks[task_id] = task_data
    await set_state(KEY_MONITORING_TASKS, user_id, raw_tasks)

    return state


# ---------------------------------------------------------------------------
# Routing functions
# ---------------------------------------------------------------------------

def _route_after_load(state: MonitoringState) -> str:
    if state.get("skip"):
        return "end"
    subgraph = (state.get("task_state") or {}).get("parsed_task", {}).get(
        "subgraph", "object_detection_subgraph"
    )
    if subgraph == "state_change_subgraph":
        return "state_change"
    if subgraph == "cross_camera_subgraph":
        return "cross_camera"
    return "object_detection"


def _route_after_baseline(state: MonitoringState) -> str:
    if state.get("skip") or state.get("_establishing_baseline"):
        return "vision_for_baseline"
    return "vision"


def _route_after_object_detection_vision(state: MonitoringState) -> str:
    """After VisionNode in object detection: check confidence threshold."""
    if state.get("skip"):
        return "end"
    analysis = state.get("current_analysis") or {}
    task_state = state.get("task_state") or {}
    parsed_task = task_state.get("parsed_task") or {}
    conf_cfg = parsed_task.get("confidence_config") or {}
    threshold = conf_cfg.get("single_source_threshold", 0.7) * 100

    query_confidence = analysis.get("query_confidence", 0)
    query_match = analysis.get("query_match", False)

    if query_match and query_confidence >= threshold:
        return "alert_prep"
    return "append_obs"


def _route_after_reasoning(state: MonitoringState) -> str:
    if state.get("skip"):
        return "end"
    if state.get("is_cross_camera"):
        return "dedup_alert"
    if state.get("should_alert"):
        return "alert"
    return "append_obs"


def _route_after_dedup(state: MonitoringState) -> str:
    if state.get("should_alert"):
        return "alert"
    return "append_obs"


# ---------------------------------------------------------------------------
# Graph construction — returns a compiled LangGraph app
# ---------------------------------------------------------------------------

def _build_graph() -> Any:
    graph = StateGraph(MonitoringState)

    # Common nodes
    graph.add_node("load_task", load_task_node)
    graph.add_node("vision", vision_node)
    graph.add_node("reasoning", reasoning_node)
    graph.add_node("alert", lambda state: state)   # placeholder; real call needs db injected
    graph.add_node("append_obs", observation_append_node)

    # Object detection subgraph node
    graph.add_node("object_detection_alert_prep", object_detection_alert_prep_node)

    # State change subgraph nodes
    graph.add_node("baseline", baseline_node)
    graph.add_node("vision_for_baseline", vision_node)
    graph.add_node("baseline_setter", baseline_setter_node)

    # Cross camera subgraph nodes
    graph.add_node("multi_source", multi_source_node)
    graph.add_node("merge_history", merge_history_node)
    graph.add_node("dedup_alert_check", dedup_alert_node)

    # Entry
    graph.set_entry_point("load_task")

    # Routing from load_task
    graph.add_conditional_edges(
        "load_task",
        _route_after_load,
        {
            "end": END,
            "object_detection": "vision",
            "state_change": "baseline",
            "cross_camera": "multi_source",
        },
    )

    # Object detection path
    graph.add_conditional_edges(
        "vision",
        _route_after_object_detection_vision,
        {
            "end": END,
            "alert_prep": "object_detection_alert_prep",
            "append_obs": "append_obs",
        },
    )
    graph.add_edge("object_detection_alert_prep", "alert")

    # State change path
    graph.add_conditional_edges(
        "baseline",
        _route_after_baseline,
        {"vision_for_baseline": "vision_for_baseline", "vision": "vision"},
    )
    graph.add_edge("vision_for_baseline", "baseline_setter")
    graph.add_edge("baseline_setter", END)

    # Cross camera path
    graph.add_edge("multi_source", "merge_history")
    graph.add_edge("merge_history", "reasoning")

    # Reasoning → dedup or alert or append
    graph.add_conditional_edges(
        "reasoning",
        _route_after_reasoning,
        {"end": END, "dedup_alert": "dedup_alert_check", "alert": "alert", "append_obs": "append_obs"},
    )
    graph.add_conditional_edges(
        "dedup_alert_check",
        _route_after_dedup,
        {"alert": "alert", "append_obs": "append_obs"},
    )

    # Alert → append
    graph.add_edge("alert", "append_obs")
    graph.add_edge("append_obs", END)

    return graph.compile()


# Compiled graph (stateless — safe to share across coroutines)
monitoring_graph = _build_graph()


# ---------------------------------------------------------------------------
# Public entry point used by camera_service.py
# ---------------------------------------------------------------------------

async def run_monitoring_graph(
    task_id: str,
    user_id: str,
    source_id: str,
    source_capabilities: dict[str, Any],
    frame_b64: str | None,
    db: AsyncSession,
    shared_analysis: dict[str, Any] | None = None,
) -> None:
    """
    Invoke the monitoring graph for one frame cycle.

    The DB session is committed here so AlertNode's inserts are persisted.
    Alerts for the passed db session are committed by the caller if needed;
    we call db.commit() only when an alert was actually created.

    `shared_analysis` lets the caller pre-run Gemini once per frame and
    share the result across all tasks watching that frame — vision_node
    detects the already-populated `current_analysis` and skips its API
    call. See backend/services/capture/capture_session_manager.py.
    """
    initial_state: MonitoringState = {
        "task_id": task_id,
        "user_id": user_id,
        "source_id": source_id,
        "source_capabilities": source_capabilities,  # type: ignore[typeddict-item]
        "frame_b64": frame_b64,
        "skip": False,
        "is_cross_camera": False,
        "should_alert": False,
        "alert_data": None,
        "current_analysis": shared_analysis,
        "reasoning_result": None,
    }

    # Patch the alert_node with the db session before running
    async def _alert_with_db(state: MonitoringState) -> MonitoringState:
        result = await alert_node(state, db)
        if result.get("_alert_id"):
            await db.commit()
        return result

    # Re-build a graph with the real alert node bound to this db session
    # (LangGraph nodes are pure callables — we replace in place per invocation)
    from langgraph.graph import StateGraph
    g = StateGraph(MonitoringState)

    g.add_node("load_task", load_task_node)
    g.add_node("vision", vision_node)
    g.add_node("reasoning", reasoning_node)
    g.add_node("alert", _alert_with_db)
    g.add_node("append_obs", observation_append_node)
    g.add_node("object_detection_alert_prep", object_detection_alert_prep_node)
    g.add_node("baseline", baseline_node)
    g.add_node("vision_for_baseline", vision_node)
    g.add_node("baseline_setter", baseline_setter_node)
    g.add_node("multi_source", multi_source_node)
    g.add_node("merge_history", merge_history_node)
    g.add_node("dedup_alert_check", dedup_alert_node)

    g.set_entry_point("load_task")
    g.add_conditional_edges("load_task", _route_after_load,
                            {"end": END, "object_detection": "vision",
                             "state_change": "baseline", "cross_camera": "multi_source"})
    g.add_conditional_edges("vision", _route_after_object_detection_vision,
                            {"end": END,
                             "alert_prep": "object_detection_alert_prep",
                             "append_obs": "append_obs"})
    g.add_edge("object_detection_alert_prep", "alert")
    g.add_conditional_edges("baseline", _route_after_baseline,
                            {"vision_for_baseline": "vision_for_baseline", "vision": "vision"})
    g.add_edge("vision_for_baseline", "baseline_setter")
    g.add_edge("baseline_setter", END)
    g.add_edge("multi_source", "merge_history")
    g.add_edge("merge_history", "reasoning")
    g.add_conditional_edges("reasoning", _route_after_reasoning,
                            {"end": END, "dedup_alert": "dedup_alert_check",
                             "alert": "alert", "append_obs": "append_obs"})
    g.add_conditional_edges("dedup_alert_check", _route_after_dedup,
                            {"alert": "alert", "append_obs": "append_obs"})
    g.add_edge("alert", "append_obs")
    g.add_edge("append_obs", END)

    compiled = g.compile()

    try:
        await compiled.ainvoke(initial_state)
    except Exception as exc:
        logger.error("monitoring_graph error (task={}, source={}): {}", task_id, source_id, exc)
