"""Monitoring Service router — Section 7.3 endpoints.

All endpoints require JWT authentication.
All DB queries are scoped by user_id.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.models.monitoring_task import MonitoringTask
from backend.models.user import User
from backend.schemas.monitoring import (
    MonitoringTaskCreate,
    MonitoringTaskCreateResponse,
    MonitoringTaskListOut,
    MonitoringTaskOut,
    MonitoringTaskUpdate,
)
from backend.services.auth.dependencies import get_current_active_user
from backend.shared.app_state import KEY_MONITORING_TASKS, MonitoringTaskState, TaskObservationHistory
from backend.shared.redis_client import get_state, set_state
from backend.agents.nodes.command_node import parse_monitoring_command

router = APIRouter(prefix="/api/v1/monitoring", tags=["monitoring"])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _load_redis_tasks(user_id: str) -> dict[str, Any]:
    raw = await get_state(KEY_MONITORING_TASKS, user_id)
    return raw or {}


async def _sync_task_to_redis(task: MonitoringTask) -> None:
    """Write / update the task entry in Redis monitoring_tasks:{user_id}."""
    redis_tasks = await _load_redis_tasks(task.user_id)
    task_state: MonitoringTaskState = {
        "task_id": task.id,
        "user_id": task.user_id,
        "raw_command": task.raw_command,
        "parsed_task": task.parsed_task,
        "scope": task.scope,
        "is_persistent": task.is_persistent,
        "status": task.status,
        "baseline_states": {},
        "observation_history": {"per_source": {}, "merged": []},
        "alert_cooldown_seconds": task.alert_cooldown_seconds,
        "last_alerted_at": task.last_alerted_at.isoformat() if task.last_alerted_at else None,
        "trigger_count": task.trigger_count,
    }
    redis_tasks[task.id] = task_state
    await set_state(KEY_MONITORING_TASKS, task.user_id, redis_tasks)


async def _remove_task_from_redis(user_id: str, task_id: str) -> None:
    redis_tasks = await _load_redis_tasks(user_id)
    redis_tasks.pop(task_id, None)
    await set_state(KEY_MONITORING_TASKS, user_id, redis_tasks)


def _infer_persistence(parsed: dict[str, Any]) -> tuple[bool, str]:
    """Return (suggest_persistent, persistence_hint) from parsed task."""
    return bool(parsed.get("suggest_persistent")), parsed.get("persistence_hint", "")


# ---------------------------------------------------------------------------
# CRUD endpoints
# ---------------------------------------------------------------------------

@router.get("/tasks", response_model=MonitoringTaskListOut)
async def list_tasks(
    status_filter: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MonitoringTaskListOut:
    stmt = select(MonitoringTask).where(MonitoringTask.user_id == current_user.id)
    if status_filter:
        stmt = stmt.where(MonitoringTask.status == status_filter)
    stmt = stmt.order_by(MonitoringTask.created_at.desc())
    result = await db.execute(stmt)
    tasks = result.scalars().all()
    return MonitoringTaskListOut(tasks=list(tasks), total=len(tasks))


@router.post("/tasks", response_model=MonitoringTaskCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_task(
    body: MonitoringTaskCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MonitoringTaskCreateResponse:
    # Parse NL command → ParsedTask. Request body field is `command`; the DB
    # column is still `raw_command`, so we bridge them here.
    parsed = await parse_monitoring_command(
        raw_command=body.command,
        context={"user_id": current_user.id},
    )

    suggest_persistent, persistence_hint = _infer_persistence(parsed)

    scope_dict = body.scope.model_dump() if body.scope else {"type": "all", "source_ids": []}
    is_persistent = body.is_persistent if body.is_persistent is not None else False
    cooldown = parsed.get("alert_config", {}).get("cooldown_seconds", 60)

    task = MonitoringTask(
        user_id=current_user.id,
        raw_command=body.command,
        parsed_task=parsed,
        scope=scope_dict,
        is_persistent=is_persistent,
        status="active",
        alert_cooldown_seconds=cooldown,
    )
    db.add(task)
    await db.commit()
    await db.refresh(task)

    # Write to Redis so monitoring_graph can pick it up immediately
    await _sync_task_to_redis(task)

    return MonitoringTaskCreateResponse(
        task=MonitoringTaskOut.model_validate(task),
        confirmation=parsed.get("confirmation", f"Monitoring for: {body.command}"),
        suggest_persistent=suggest_persistent,
        persistence_hint=persistence_hint
            or "Keep this task running after you stop the session?",
    )


@router.get("/tasks/{task_id}", response_model=MonitoringTaskOut)
async def get_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MonitoringTaskOut:
    result = await db.execute(
        select(MonitoringTask).where(
            MonitoringTask.id == task_id,
            MonitoringTask.user_id == current_user.id,
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Monitoring task not found")
    return MonitoringTaskOut.model_validate(task)


@router.patch("/tasks/{task_id}", response_model=MonitoringTaskOut)
async def update_task(
    task_id: str,
    body: MonitoringTaskUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MonitoringTaskOut:
    result = await db.execute(
        select(MonitoringTask).where(
            MonitoringTask.id == task_id,
            MonitoringTask.user_id == current_user.id,
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Monitoring task not found")

    if body.status is not None:
        if body.status not in ("active", "paused"):
            raise HTTPException(status_code=422, detail="status must be 'active' or 'paused'")
        task.status = body.status
    if body.is_persistent is not None:
        task.is_persistent = body.is_persistent
    if body.scope is not None:
        task.scope = body.scope.model_dump()
    if body.alert_cooldown_seconds is not None:
        task.alert_cooldown_seconds = body.alert_cooldown_seconds

    await db.commit()
    await db.refresh(task)
    await _sync_task_to_redis(task)

    return MonitoringTaskOut.model_validate(task)


@router.delete("/tasks/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> None:
    result = await db.execute(
        select(MonitoringTask).where(
            MonitoringTask.id == task_id,
            MonitoringTask.user_id == current_user.id,
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Monitoring task not found")

    await db.delete(task)
    await db.commit()
    await _remove_task_from_redis(current_user.id, task_id)


@router.post("/tasks/{task_id}/stop", response_model=MonitoringTaskOut)
async def stop_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> MonitoringTaskOut:
    result = await db.execute(
        select(MonitoringTask).where(
            MonitoringTask.id == task_id,
            MonitoringTask.user_id == current_user.id,
        )
    )
    task = result.scalar_one_or_none()
    if not task:
        raise HTTPException(status_code=404, detail="Monitoring task not found")

    task.status = "completed"
    await db.commit()
    await db.refresh(task)
    await _sync_task_to_redis(task)

    return MonitoringTaskOut.model_validate(task)


# NOTE: /ws/monitoring is mounted directly on the FastAPI app in
# backend/main.py so it lands at /ws/monitoring (not at
# /api/v1/monitoring/ws/monitoring which this router's prefix would force).
