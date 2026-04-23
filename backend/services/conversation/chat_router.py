"""Chat router — text chat (Mode B) + conversation history CRUD.

Plan reference: Section 7.4 of docs/thirdeye_v2_plan.md.

Endpoints:
  POST   /api/v1/chat
  GET    /api/v1/chat/history/{conversation_id}
  DELETE /api/v1/chat/history/{conversation_id}

All endpoints are user-scoped via get_current_active_user. History lives
in Redis (see services/conversation/history.py).
"""
from __future__ import annotations

import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, status

from backend.agents.conversation_graph import run_conversation_graph
from backend.models.user import User
from backend.schemas.chat import (
    ChatRequest,
    ChatResponse,
    ConversationHistoryOut,
    ConversationTurnOut,
    SourceMemory,
)
from backend.services.auth.dependencies import get_current_active_user
from backend.services.conversation.history import (
    clear_history,
    get_history,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


@router.post("", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    current_user: User = Depends(get_current_active_user),
) -> ChatResponse:
    conversation_id = request.conversation_id or str(uuid.uuid4())

    result = await run_conversation_graph(
        user_id=current_user.id,
        conversation_id=conversation_id,
        query=request.message,
    )

    sources: list[SourceMemory] = []
    for mem in result.get("memories", []):
        sources.append(
            SourceMemory(
                id=mem["id"],
                created_at=mem.get("created_at"),
                place_name=mem.get("place_name"),
                summary=mem.get("summary"),
                confidence=result.get("confidence"),
                source_id=mem.get("source_id"),
                source_type=mem.get("source_type"),
            )
        )

    return ChatResponse(
        answer=result["answer"],
        confidence=result.get("confidence", "low"),
        sources=sources,
        follow_ups=result.get("follow_ups", []),
        conversation_id=conversation_id,
    )


@router.get(
    "/history/{conversation_id}",
    response_model=ConversationHistoryOut,
)
async def get_conversation_history(
    conversation_id: str,
    current_user: User = Depends(get_current_active_user),
) -> ConversationHistoryOut:
    history = await get_history(current_user.id, conversation_id)
    turns = [
        ConversationTurnOut(
            role=t.get("role", "user"),
            content=t.get("content", ""),
            timestamp=t.get("timestamp", ""),
            memory_ids_used=t.get("memory_ids_used", []),
        )
        for t in history
    ]
    return ConversationHistoryOut(
        conversation_id=conversation_id,
        turns=turns,
        total=len(turns),
    )


@router.delete(
    "/history/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_conversation_history(
    conversation_id: str,
    current_user: User = Depends(get_current_active_user),
) -> None:
    await clear_history(current_user.id, conversation_id)
    return None
