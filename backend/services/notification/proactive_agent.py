"""Proactive Notification Agent — new_capture_complete trigger.

Fires after the memory arm finishes writing a Memory row. The agent looks
for *connected context* (unresolved action items in the last 30 days + any
semantically similar past memories), asks Claude Haiku for one short nudge,
and inserts a Notification row + WS broadcast + push dispatch.

Design rules (docs/functional_plan.md §2, §7.7):
  * Single public entry point: ``on_new_capture(user_id, memory_id)``.
  * Fire-and-forget: callers never await this for their happy path and we
    never raise. Any unexpected exception is logged and swallowed so the
    memory pipeline stays green.
  * Aggressive dedup: if Claude returns ``NULL`` (or starts with NULL), or
    a notification for the same memory was emitted in the last 60 s, we
    skip emission. A silent proactive agent beats a noisy one.
  * Reuses ``/ws/alerts`` with ``type:"notification"`` — no new channel.
  * Location-change + calendar-overlap triggers are deferred (plan §7).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from loguru import logger
from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.config import settings
from backend.database import async_session_factory
from backend.models.capture_session import CaptureSession
from backend.models.entity import Entity
from backend.models.memory import Memory
from backend.models.notification import Notification
from backend.models.user import User
from backend.services.memory.hybrid_search import hybrid_search
from backend.services.notification import push_service
from backend.shared.websocket_manager import broadcast


TRIGGER_EVENT = "new_capture_complete"
DEDUP_WINDOW_SECONDS = 60
ACTION_ITEM_WINDOW_DAYS = 30
SIMILAR_TOP_K = 5
MAX_MESSAGE_CHARS = 180

_CLAUDE_SYSTEM_PROMPT = (
    "You are Third Eye's proactive assistant. The user just recorded a new "
    "memory. Based on the memory + related past memories + pending action "
    "items below, produce ONE concise natural-language nudge (max 180 "
    "chars, no emoji, no markdown). If nothing is worth surfacing, respond "
    "with the exact token NULL."
)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

async def on_new_capture(user_id: str, memory_id: str) -> None:
    """Evaluate proactive triggers for a newly-stored Memory and maybe
    emit a Notification. Fire-and-forget from the caller — never raises."""
    try:
        async with async_session_factory() as db:
            memory = await _load_memory(db, memory_id)
            if memory is None:
                logger.debug("proactive_agent: memory {} not found — skip", memory_id)
                return
            if memory.user_id != user_id:
                logger.warning(
                    "proactive_agent: memory {} belongs to {}, got {} — skip",
                    memory_id, memory.user_id, user_id,
                )
                return
            if memory.tier == 3:
                logger.debug(
                    "proactive_agent: memory {} is tier 3 — skip", memory_id
                )
                return

            if await _recent_duplicate_exists(db, user_id, memory_id):
                logger.info(
                    "proactive_agent: recent notification exists for memory={} — skip",
                    memory_id,
                )
                return

            action_items = await _fetch_pending_action_items(db, user_id)
            similar = await _fetch_similar_memories(db, memory, user_id)
            similar_with_overlap = _memories_with_shared_entity(memory, similar)

            if not action_items and not similar_with_overlap:
                logger.info(
                    "proactive_agent: no signals for memory={} — skip", memory_id
                )
                return

            message = await _draft_message(
                memory=memory,
                action_items=action_items,
                similar_memories=similar_with_overlap,
            )
            if message is None:
                logger.info(
                    "proactive_agent: Claude returned NULL for memory={} — skip",
                    memory_id,
                )
                return

            memory_ids = [memory_id] + [m["id"] for m in similar_with_overlap]
            notification = await _insert_notification(
                db, user_id=user_id, message=message, memory_ids=memory_ids
            )

            await _broadcast(user_id, notification)

            delivered = await _dispatch_push(db, user_id, notification)
            if delivered:
                notification.delivered = True
                await db.commit()

            logger.info(
                "proactive_agent: emitted notification={} user={} memory={} "
                "action_items={} similar={} pushed={}",
                notification.id, user_id, memory_id,
                len(action_items), len(similar_with_overlap), delivered,
            )
    except Exception as exc:  # pragma: no cover — fire-and-forget
        logger.exception(
            "proactive_agent: on_new_capture crashed user={} memory={}: {}",
            user_id, memory_id, exc,
        )


# ---------------------------------------------------------------------------
# Data gathering
# ---------------------------------------------------------------------------

async def _load_memory(db: AsyncSession, memory_id: str) -> Optional[Memory]:
    result = await db.execute(
        select(Memory)
        .options(selectinload(Memory.entities))
        .where(Memory.id == memory_id)
    )
    return result.scalar_one_or_none()


async def _recent_duplicate_exists(
    db: AsyncSession, user_id: str, memory_id: str
) -> bool:
    """Cheap dedup: any notification in the last DEDUP_WINDOW_SECONDS that
    already references this memory_id in its ``memory_ids`` array."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=DEDUP_WINDOW_SECONDS)
    result = await db.execute(
        select(Notification.id).where(
            Notification.user_id == user_id,
            Notification.created_at >= cutoff,
            Notification.memory_ids.op("?")(memory_id),
        )
    )
    return result.first() is not None


async def _fetch_pending_action_items(
    db: AsyncSession, user_id: str
) -> list[dict[str, Any]]:
    """Action-item entities on any memory whose capture_sessions.ended_at
    falls in the last ACTION_ITEM_WINDOW_DAYS. Pragmatic v1 — no resolution
    tracking yet. Returns a compact list of {value, memory_id, created_at}.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=ACTION_ITEM_WINDOW_DAYS)
    stmt = (
        select(Entity.value, Entity.memory_id, Memory.created_at)
        .join(Memory, Memory.id == Entity.memory_id)
        .join(CaptureSession, CaptureSession.id == Memory.session_id)
        .where(
            and_(
                Memory.user_id == user_id,
                Entity.type == "action_item",
                CaptureSession.ended_at.is_not(None),
                CaptureSession.ended_at >= cutoff,
            )
        )
        .order_by(Memory.created_at.desc())
        .limit(10)
    )
    result = await db.execute(stmt)
    return [
        {
            "value": row.value,
            "memory_id": row.memory_id,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }
        for row in result.all()
    ]


async def _fetch_similar_memories(
    db: AsyncSession, memory: Memory, user_id: str
) -> list[dict[str, Any]]:
    """Hybrid-search for semantically similar past memories and hydrate
    summaries + entities for the ones we keep. The current memory itself is
    filtered out of the results."""
    query_text = memory.summary or memory.transcript or ""
    if not query_text.strip():
        return []

    try:
        hits = await hybrid_search(
            db=db,
            query_text=query_text,
            user_id=user_id,
            top_k=SIMILAR_TOP_K,
        )
    except Exception as exc:
        logger.warning("proactive_agent: hybrid_search failed: {}", exc)
        return []

    other_ids = [h["memory_id"] for h in hits if h["memory_id"] != memory.id]
    if not other_ids:
        return []

    stmt = (
        select(Memory)
        .options(selectinload(Memory.entities))
        .where(Memory.id.in_(other_ids), Memory.user_id == user_id)
    )
    result = await db.execute(stmt)
    memories = {m.id: m for m in result.scalars().all()}

    hydrated: list[dict[str, Any]] = []
    for mid in other_ids:
        mem = memories.get(mid)
        if mem is None:
            continue
        hydrated.append({
            "id": mem.id,
            "summary": mem.summary or (mem.transcript or "")[:200],
            "created_at": mem.created_at.isoformat() if mem.created_at else None,
            "entities": [
                {"type": e.type, "value": e.value} for e in mem.entities
            ],
        })
    return hydrated


def _memories_with_shared_entity(
    memory: Memory, candidates: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Keep only candidates that share at least one entity VALUE with the
    just-stored memory. This tightens the nudges so Claude isn't asked to
    connect unrelated captures."""
    if not memory.entities:
        return []
    own_values = {e.value.lower() for e in memory.entities if e.value}
    if not own_values:
        return []

    kept: list[dict[str, Any]] = []
    for cand in candidates:
        cand_values = {
            (e.get("value") or "").lower() for e in cand.get("entities", [])
        }
        if cand_values & own_values:
            kept.append(cand)
    return kept


# ---------------------------------------------------------------------------
# Claude Haiku draft — thin helper, does not reuse summarization_service
# ---------------------------------------------------------------------------

async def _draft_message(
    memory: Memory,
    action_items: list[dict[str, Any]],
    similar_memories: list[dict[str, Any]],
) -> Optional[str]:
    """Ask Claude Haiku for one ~180-char nudge or the token NULL."""
    if not settings.anthropic_api_key:
        logger.warning("proactive_agent: ANTHROPIC_API_KEY missing — skip draft")
        return None

    try:
        from langchain_anthropic import ChatAnthropic
    except ImportError as exc:
        logger.warning(
            "proactive_agent: langchain_anthropic not installed ({}); skip",
            exc,
        )
        return None

    prompt = _build_prompt(memory, action_items, similar_memories)

    try:
        llm = ChatAnthropic(
            model="claude-haiku-4-5-20251001",
            max_tokens=200,
            temperature=0.4,
            api_key=settings.anthropic_api_key,
            timeout=20,
        )
        response = await llm.ainvoke(
            [
                ("system", _CLAUDE_SYSTEM_PROMPT),
                ("user", prompt),
            ]
        )
        raw = (getattr(response, "content", "") or "").strip()
    except Exception as exc:
        logger.warning("proactive_agent: Claude draft failed: {}", exc)
        return None

    if not raw:
        return None
    # Claude may wrap in quotes or leading text; normalise.
    cleaned = raw.strip().strip("`").strip('"').strip("'")
    if cleaned.upper().startswith("NULL"):
        return None
    if len(cleaned) > MAX_MESSAGE_CHARS:
        cleaned = cleaned[: MAX_MESSAGE_CHARS - 1].rstrip() + "…"
    return cleaned


def _build_prompt(
    memory: Memory,
    action_items: list[dict[str, Any]],
    similar_memories: list[dict[str, Any]],
) -> str:
    lines: list[str] = []
    lines.append("=== New memory ===")
    lines.append((memory.summary or memory.transcript or "").strip()[:1200])
    if memory.entities:
        ent_strs = [f"{e.type}:{e.value}" for e in memory.entities][:10]
        lines.append("Entities: " + ", ".join(ent_strs))

    if action_items:
        lines.append("")
        lines.append("=== Pending action items (last 30 days) ===")
        for ai in action_items[:6]:
            lines.append(f"- {ai['value']} (memory {ai['memory_id'][:8]})")

    if similar_memories:
        lines.append("")
        lines.append("=== Related past memories (shared entities) ===")
        for m in similar_memories[:5]:
            summ = (m.get("summary") or "").strip().replace("\n", " ")
            lines.append(f"- {summ[:220]}")

    lines.append("")
    lines.append(
        "Produce ONE nudge (<=180 chars) that connects the new memory to "
        "these pending threads, OR respond with NULL if nothing is worth "
        "surfacing."
    )
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Persist + broadcast + push
# ---------------------------------------------------------------------------

async def _insert_notification(
    db: AsyncSession,
    *,
    user_id: str,
    message: str,
    memory_ids: list[str],
) -> Notification:
    notif = Notification(
        user_id=user_id,
        trigger_event=TRIGGER_EVENT,
        message=message,
        memory_ids=memory_ids,
        is_read=False,
        delivered=False,
    )
    db.add(notif)
    await db.commit()
    await db.refresh(notif)
    return notif


def _notification_to_dict(notif: Notification) -> dict[str, Any]:
    """Serialise a Notification row into the exact shape the frontend's
    ``NotificationItem`` interface expects. Mirrors the pattern W6 put in
    place for ``_alert_to_dict``.
    """
    return {
        "id": notif.id,
        "user_id": notif.user_id,
        "trigger_event": notif.trigger_event,
        "message": notif.message,
        "memory_ids": notif.memory_ids,
        "is_read": notif.is_read,
        "delivered": notif.delivered,
        "created_at": notif.created_at.isoformat(),
    }


async def _broadcast(user_id: str, notif: Notification) -> None:
    try:
        await broadcast(
            user_id,
            "alerts",
            {
                "type": "notification",
                "timestamp": datetime.utcnow().isoformat(),
                "notification": _notification_to_dict(notif),
            },
        )
    except Exception as exc:  # pragma: no cover — broadcast failure is log-only
        logger.warning("proactive_agent: ws broadcast failed: {}", exc)


async def _dispatch_push(
    db: AsyncSession, user_id: str, notif: Notification
) -> bool:
    """Send the notification as an FCM push. Returns True on success.

    Push failures must never raise — a missing token or Firebase misconfig
    should leave the Notification row intact with delivered=False.
    """
    try:
        user = await db.get(User, user_id)
    except Exception as exc:
        logger.warning(
            "proactive_agent: failed to load user {} for push: {}", user_id, exc
        )
        return False
    if user is None or not user.fcm_token:
        return False

    try:
        return await push_service.send_push(
            fcm_token=user.fcm_token,
            title="Third Eye — new connection",
            body=notif.message,
            data={
                "notification_id": notif.id,
                "trigger_event": notif.trigger_event,
                "type": "proactive_notification",
            },
        )
    except Exception as exc:
        logger.warning("proactive_agent: push dispatch failed: {}", exc)
        return False
