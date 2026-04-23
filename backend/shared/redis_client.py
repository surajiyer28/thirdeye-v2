"""Async Redis client with user-scoped state helpers.

All Redis keys in Third Eye are namespaced by user_id to enforce isolation.
See Section 6.1 of docs/thirdeye_v2_plan.md for the key structure.
"""
from __future__ import annotations

import json
from typing import Any, Optional

from redis.asyncio import Redis, from_url

from backend.config import settings

_redis: Optional[Redis] = None


def get_redis() -> Redis:
    """Return the module-level async Redis client, creating it on first use."""
    global _redis
    if _redis is None:
        _redis = from_url(
            settings.redis_url,
            encoding="utf-8",
            decode_responses=True,
        )
    return _redis


async def close_redis() -> None:
    global _redis
    if _redis is not None:
        await _redis.aclose()
        _redis = None


def _scoped_key(namespace: str, user_id: str, suffix: str | None = None) -> str:
    key = f"{namespace}:{user_id}"
    if suffix:
        key = f"{key}:{suffix}"
    return key


async def get_state(
    namespace: str,
    user_id: str,
    suffix: str | None = None,
) -> Any | None:
    """Read a JSON-serialised state object keyed by (namespace, user_id[, suffix])."""
    client = get_redis()
    raw = await client.get(_scoped_key(namespace, user_id, suffix))
    return json.loads(raw) if raw else None


async def set_state(
    namespace: str,
    user_id: str,
    value: Any,
    suffix: str | None = None,
    ttl_seconds: int | None = None,
) -> None:
    """Write a JSON-serialised state object, optionally with TTL."""
    client = get_redis()
    key = _scoped_key(namespace, user_id, suffix)
    payload = json.dumps(value)
    if ttl_seconds is not None:
        await client.setex(key, ttl_seconds, payload)
    else:
        await client.set(key, payload)


async def delete_state(
    namespace: str,
    user_id: str,
    suffix: str | None = None,
) -> None:
    client = get_redis()
    await client.delete(_scoped_key(namespace, user_id, suffix))
