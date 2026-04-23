"""LangGraph Conversation Graph.

Plan reference: Phase 4, step 7 and Section 7.4 of docs/thirdeye_v2_plan.md.

Flow:

    QueryParseNode → HybridSearchNode → ContextInjectionNode → AnswerNode

- QueryParseNode        — Claude parses the query into intent/entities/time.
- HybridSearchNode      — vector + graph + temporal search, RRF-ranked.
- ContextInjectionNode  — loads the full memory rows (joined with entities
                          and capture_session place_name), user-scoped.
- AnswerNode            — Claude generates the grounded answer.

All reads are scoped by user_id. History comes from Redis via
backend.services.conversation.history (not any in-memory cache).
"""
from __future__ import annotations

import logging
from typing import Any

from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import async_session_factory
from backend.models.capture_session import CaptureSession
from backend.models.entity import Entity
from backend.models.memory import Memory
from backend.services.conversation.answer_generator import get_answer_generator
from backend.services.conversation.history import (
    append_turn,
    get_history,
    to_anthropic_messages,
)
from backend.services.conversation.query_parser import get_query_parser
from backend.services.memory.fusion_ranker import reciprocal_rank_fusion
from backend.services.memory.hybrid_search import hybrid_search
from backend.shared.app_state import ConversationGraphState

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _load_memories(
    db: AsyncSession, memory_ids: list[str], user_id: str
) -> list[dict[str, Any]]:
    """Load memories + entities + place_name, scoped to user_id.

    user_id scoping: even if a memory_id leaks from another channel, we refuse
    to load it if Memory.user_id != user_id. This is defense-in-depth on top
    of user-scoped hybrid_search.
    """
    if not memory_ids:
        return []

    result = await db.execute(
        select(Memory).where(
            Memory.id.in_(memory_ids),
            Memory.user_id == user_id,
        )
    )
    memories = result.scalars().all()

    loaded: list[dict[str, Any]] = []
    for mem in memories:
        ent_result = await db.execute(
            select(Entity).where(Entity.memory_id == mem.id)
        )
        entities = [
            {"type": e.type, "value": e.value}
            for e in ent_result.scalars().all()
        ]

        place_name: str | None = None
        if mem.session_id:
            session = await db.get(CaptureSession, mem.session_id)
            place_name = session.place_name if session else None

        loaded.append(
            {
                "id": mem.id,
                "created_at": mem.created_at.isoformat() if mem.created_at else "",
                "summary": mem.summary,
                "transcript": mem.transcript,
                "image_refs": mem.image_refs,
                "entities": entities,
                "place_name": place_name,
                "duration_sec": mem.duration_sec,
                "source_id": mem.source_id,
                "source_type": mem.source_type,
            }
        )

    return loaded


# ---------------------------------------------------------------------------
# Nodes
# ---------------------------------------------------------------------------

async def query_parse_node(
    state: ConversationGraphState,
) -> ConversationGraphState:
    parser = get_query_parser()
    parsed = parser.parse(state["query"])
    logger.info(
        "Parsed query for user=%s: %s", state.get("user_id"), parsed
    )
    return {**state, "parsed_query": parsed}


async def hybrid_search_node(
    state: ConversationGraphState,
    *,
    db: AsyncSession,
) -> ConversationGraphState:
    parsed = state.get("parsed_query") or {}
    parser = get_query_parser()
    time_start, time_end = parser.resolve_time_range(parsed)

    results = await hybrid_search(
        db=db,
        query_text=state["query"],
        user_id=state["user_id"],
        entities=parsed.get("entities", []),
        time_start=time_start,
        time_end=time_end,
    )
    ranked = reciprocal_rank_fusion(results)
    top = ranked[:5]

    top_confidence = top[0].get("confidence", "low") if top else "low"
    return {**state, "search_hits": top, "top_confidence": top_confidence}


async def context_injection_node(
    state: ConversationGraphState,
    *,
    db: AsyncSession,
) -> ConversationGraphState:
    memory_ids = [h["memory_id"] for h in state.get("search_hits", [])]
    memories = await _load_memories(db, memory_ids, state["user_id"])

    history = await get_history(state["user_id"], state["conversation_id"])

    return {**state, "memories": memories, "history": history}


async def answer_node(
    state: ConversationGraphState,
) -> ConversationGraphState:
    generator = get_answer_generator()
    history_msgs = to_anthropic_messages(state.get("history", []))

    result = generator.generate(
        query=state["query"],
        memories=state.get("memories", []),
        confidence=state.get("top_confidence", "low"),
        conversation_history=history_msgs or None,
    )

    return {
        **state,
        "answer": result["answer"],
        "follow_ups": result.get("follow_ups", []),
        "source_memory_ids": result.get("source_memory_ids", []),
    }


# ---------------------------------------------------------------------------
# Graph construction
# ---------------------------------------------------------------------------

def build_conversation_graph(db: AsyncSession):
    """Build a graph instance with the DB session captured in closures.

    LangGraph nodes take state only; DB is injected by wrapping the async
    functions that need it.
    """
    graph = StateGraph(ConversationGraphState)

    async def _search(state):
        return await hybrid_search_node(state, db=db)

    async def _context(state):
        return await context_injection_node(state, db=db)

    graph.add_node("query_parse", query_parse_node)
    graph.add_node("hybrid_search", _search)
    graph.add_node("context_injection", _context)
    graph.add_node("answer", answer_node)

    graph.set_entry_point("query_parse")
    graph.add_edge("query_parse", "hybrid_search")
    graph.add_edge("hybrid_search", "context_injection")
    graph.add_edge("context_injection", "answer")
    graph.add_edge("answer", END)

    return graph.compile()


async def run_conversation_graph(
    *,
    user_id: str,
    conversation_id: str,
    query: str,
) -> dict[str, Any]:
    """Public entry point.

    Opens a short-lived AsyncSession, runs the graph, persists the user +
    assistant turns to Redis history, and returns a dict ready to be
    serialised into a ChatResponse.
    """
    async with async_session_factory() as db:
        graph = build_conversation_graph(db)

        initial: ConversationGraphState = {
            "user_id": user_id,
            "conversation_id": conversation_id,
            "query": query,
        }
        final_state: dict[str, Any] = await graph.ainvoke(initial)

    answer = final_state.get("answer", "")
    memory_ids_used = final_state.get("source_memory_ids", [])

    await append_turn(user_id, conversation_id, "user", query)
    await append_turn(
        user_id,
        conversation_id,
        "assistant",
        answer,
        memory_ids_used=memory_ids_used,
    )

    return {
        "answer": answer,
        "confidence": final_state.get("top_confidence", "low"),
        "follow_ups": final_state.get("follow_ups", []),
        "memories": final_state.get("memories", []),
        "source_memory_ids": memory_ids_used,
    }
