"""Pydantic schemas for monitoring tasks."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Inner objects — mirror the parsed_task JSON structure (Section 5.1)
# ---------------------------------------------------------------------------

class ConfidenceConfig(BaseModel):
    single_source_threshold: float = 0.7
    cross_source_threshold: float = 0.6
    activity_threshold: float = 0.5


class AlertConfig(BaseModel):
    cooldown_seconds: int = 60
    severity: str = "WARNING"          # CRITICAL | WARNING | INFO
    delivery: list[str] = Field(default_factory=lambda: ["websocket", "email"])
    message_template: str = ""


class ParsedTask(BaseModel):
    task_type: str                      # object_detection | activity_detection | state_change_detection | anomaly_detection
    target: str
    query_type: str = "object"          # object | activity | state_change
    requires_baseline: bool = False
    baseline_description: str = ""
    expected_change: str = ""
    confidence_config: ConfidenceConfig = Field(default_factory=ConfidenceConfig)
    subgraph: str = "object_detection_subgraph"   # routing hint for monitoring_graph
    alert_config: AlertConfig = Field(default_factory=AlertConfig)
    understood_intent: str = ""
    confirmation: str = ""


class TaskScope(BaseModel):
    type: str = "all"                   # all | specific | conditional
    source_ids: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------

class MonitoringTaskCreate(BaseModel):
    """Body for POST /monitoring/tasks — user provides only a natural-language command."""
    command: str = Field(..., min_length=3)
    scope: Optional[TaskScope] = None
    is_persistent: Optional[bool] = None   # None = ask user; set by client after confirmation


class MonitoringTaskUpdate(BaseModel):
    """Body for PATCH /monitoring/tasks/{id}."""
    status: Optional[str] = None           # active | paused
    is_persistent: Optional[bool] = None
    scope: Optional[TaskScope] = None
    alert_cooldown_seconds: Optional[int] = None


# ---------------------------------------------------------------------------
# Response schemas
# ---------------------------------------------------------------------------

class MonitoringTaskOut(BaseModel):
    model_config = {"from_attributes": True}

    id: str
    user_id: str
    raw_command: str
    parsed_task: dict[str, Any]
    scope: dict[str, Any]
    is_persistent: bool
    status: str
    alert_cooldown_seconds: int
    last_alerted_at: Optional[datetime] = None
    trigger_count: int
    created_at: datetime
    expires_at: Optional[datetime] = None


class MonitoringTaskCreateResponse(BaseModel):
    """Returned after POST — includes the parsed task for user confirmation."""
    task: MonitoringTaskOut
    confirmation: str           # Human-readable: "I'll watch for X on all cameras."
    suggest_persistent: bool    # Hint for frontend persistence-confirmation modal
    persistence_hint: str       # e.g. "Keep this task running after you stop the session?"


class MonitoringTaskListOut(BaseModel):
    tasks: list[MonitoringTaskOut]
    total: int
