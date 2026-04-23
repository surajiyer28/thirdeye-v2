"""Gemini Live session (Mode A).

Plan reference: Section 7.4 of docs/thirdeye_v2_plan.md.

Client model:
  The Gemini Live model (models/gemini-3.1-flash-live-preview) is not available via
  Vertex AI on the configured GCP project, so the Live client uses the
  public Generative Language API via settings.gemini_api_key. All other
  Gemini usages (vision_node, command_node) continue to use Vertex AI +
  Application Default Credentials.

Model: models/gemini-3.1-flash-live-preview (per plan Section 7.4 + Phase 4 step 5).

Responsibilities of this module:
  * open_live_session()         — async context manager wrapping
                                  `client.aio.live.connect(...)`
  * build_system_instruction()  — per-user dynamic instruction with recent
                                  memories / monitoring tasks
  * fetch_memory_context()      — run hybrid_search for a query snippet and
                                  return top memories for injection

The WebSocket bridge (client <-> Gemini Live) lives in live_router.py.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any

from google import genai
from google.genai import types as genai_types
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import settings
from backend.database import async_session_factory
from backend.models.memory import Memory
from backend.models.monitoring_task import MonitoringTask
from backend.services.memory.fusion_ranker import reciprocal_rank_fusion
from backend.services.memory.hybrid_search import hybrid_search

logger = logging.getLogger(__name__)

LIVE_MODEL = "models/gemini-3.1-flash-live-preview"


def get_live_client() -> genai.Client:
    """Construct a Gemini client for Live sessions using the API key.

    Live (models/gemini-3.1-flash-live-preview) is not exposed via Vertex AI on the
    current GCP project, so this path uses the public GenAI API.
    """
    return genai.Client(
        api_key=settings.gemini_api_key,
        http_options={"api_version": "v1beta"},
    )


async def _recent_memory_summaries(
    db: AsyncSession, user_id: str, limit: int = 5
) -> list[str]:
    """Return up to `limit` short summaries from the user's recent memories."""
    result = await db.execute(
        select(Memory)
        .where(Memory.user_id == user_id)
        .order_by(Memory.created_at.desc())
        .limit(limit)
    )
    rows = result.scalars().all()
    return [
        (m.summary or m.transcript or "")[:160].strip()
        for m in rows
        if (m.summary or m.transcript)
    ]


async def _active_task_summaries(
    db: AsyncSession, user_id: str, limit: int = 5
) -> list[str]:
    """Return up to `limit` active monitoring task raw commands."""
    result = await db.execute(
        select(MonitoringTask)
        .where(
            MonitoringTask.user_id == user_id,
            MonitoringTask.status == "active",
        )
        .order_by(MonitoringTask.created_at.desc())
        .limit(limit)
    )
    rows = result.scalars().all()
    return [t.raw_command for t in rows]


async def build_system_instruction(
    user_id: str,
    place_name: str | None = None,
) -> str:
    """Build the per-session system instruction for Gemini Live.

    Pulls recent memories + active monitoring tasks from Postgres, all
    user-scoped.
    """
    async with async_session_factory() as db:
        memory_summaries = await _recent_memory_summaries(db, user_id)
        task_summaries = await _active_task_summaries(db, user_id)

    now = datetime.now(timezone.utc).isoformat()
    loc = place_name or "unknown"
    mem_block = "\n".join(f"  - {s}" for s in memory_summaries) or "  (none)"
    task_block = "\n".join(f"  - {s}" for s in task_summaries) or "  (none)"

    return (
        "You are Third Eye, an ambient intelligence assistant.\n"
        "You have access to the user's memory — things they have seen, heard, "
        "and experienced. When answering, ground your responses in their "
        "actual memories when relevant. Keep answers warm and concise.\n"
        f"Current time: {now}\n"
        f"Current location: {loc}\n"
        "Active monitoring tasks:\n"
        f"{task_block}\n"
        "Recent memories:\n"
        f"{mem_block}\n"
    )


async def fetch_memory_context(
    user_id: str, query_text: str, top_k: int = 3
) -> list[dict[str, Any]]:
    """Run hybrid search for the user's latest utterance.

    Returns up to `top_k` lightweight memory dicts suitable for injection as
    extra Gemini Live turn context.
    """
    async with async_session_factory() as db:
        hits = await hybrid_search(
            db=db,
            query_text=query_text,
            user_id=user_id,
        )
        ranked = reciprocal_rank_fusion(hits)[:top_k]
        if not ranked:
            return []

        memory_ids = [r["memory_id"] for r in ranked]
        result = await db.execute(
            select(Memory).where(
                Memory.id.in_(memory_ids),
                Memory.user_id == user_id,
            )
        )
        memories = result.scalars().all()

        return [
            {
                "id": m.id,
                "created_at": m.created_at.isoformat() if m.created_at else "",
                "summary": m.summary,
                "snippet": (m.summary or m.transcript or "")[:240],
            }
            for m in memories
        ]


def build_live_config(system_instruction: str) -> genai_types.LiveConnectConfig:
    """LiveConnect config: audio + text modalities, custom system instruction."""
    return genai_types.LiveConnectConfig(
        response_modalities=["AUDIO", "TEXT"],
        system_instruction=genai_types.Content(
            parts=[genai_types.Part(text=system_instruction)]
        ),
    )


def open_live_session(system_instruction: str):
    """Return the Gemini Live async context manager.

    Usage:
        async with open_live_session(instr) as session:
            await session.send(...)
            async for resp in session.receive():
                ...
    """
    client = get_live_client()
    config = build_live_config(system_instruction)
    return client.aio.live.connect(model=LIVE_MODEL, config=config)
