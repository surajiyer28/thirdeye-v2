"""Redis-backed conversation history.

Plan reference: Section 7.4 of docs/thirdeye_v2_plan.md.
CRITICAL: NOT an in-memory dict — all history lives in Redis with TTL
and user-scoped keys. This enables horizontal scaling across workers.

Key pattern:  conversation:{user_id}:{conversation_id}
TTL:          24 hours (86_400 s)
Max turns:    20 (oldest dropped)
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Any

from backend.shared.redis_client import get_redis

logger = logging.getLogger(__name__)

MAX_TURNS = 20
TTL_SECONDS = 86_400  # 24 hours


def _key(user_id: str, conversation_id: str) -> str:
    return f"conversation:{user_id}:{conversation_id}"


async def get_history(user_id: str, conversation_id: str) -> list[dict[str, Any]]:
    """Return the list of turns for this (user, conversation)."""
    client = get_redis()
    raw = await client.get(_key(user_id, conversation_id))
    if not raw:
        return []
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        logger.warning(
            "Corrupt conversation history for user=%s conv=%s; resetting",
            user_id,
            conversation_id,
        )
        return []


async def append_turn(
    user_id: str,
    conversation_id: str,
    role: str,
    content: str,
    memory_ids_used: list[str] | None = None,
) -> None:
    """Append a turn and refresh TTL. Keeps the most recent MAX_TURNS."""
    client = get_redis()
    key = _key(user_id, conversation_id)
    history = await get_history(user_id, conversation_id)
    history.append(
        {
            "role": role,
            "content": content,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "memory_ids_used": memory_ids_used or [],
        }
    )
    history = history[-MAX_TURNS:]
    await client.setex(key, TTL_SECONDS, json.dumps(history))


async def clear_history(user_id: str, conversation_id: str) -> None:
    client = get_redis()
    await client.delete(_key(user_id, conversation_id))


def to_anthropic_messages(history: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Convert stored turns to Anthropic messages format.

    Anthropic's API expects alternating {role, content} dicts with role in
    {"user", "assistant"}. We drop any other roles defensively.
    """
    out: list[dict[str, str]] = []
    for turn in history:
        role = turn.get("role")
        if role not in ("user", "assistant"):
            continue
        out.append({"role": role, "content": turn.get("content", "")})
    return out
