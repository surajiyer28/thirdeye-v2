"""Pydantic schemas for the Conversation Service (chat + live).

Adapted from recall-ai/recallai/app/schemas/chat.py.
V2 additions:
  - ConversationTurnOut / ConversationHistoryOut for /chat/history
  - LiveSessionState for WebSocket status messages
  - SourceMemory gains source_id (which camera/phone/glasses it came from)
"""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


# ---------------------------------------------------------------------------
# Request bodies
# ---------------------------------------------------------------------------

class ChatRequest(BaseModel):
    """Body for POST /api/v1/chat."""
    message: str = Field(..., min_length=1)
    conversation_id: Optional[str] = None


# ---------------------------------------------------------------------------
# Cited memories
# ---------------------------------------------------------------------------

class SourceMemory(BaseModel):
    """A memory cited as a source for an answer."""
    id: str
    created_at: Optional[str] = None
    place_name: Optional[str] = None
    summary: Optional[str] = None
    confidence: Optional[str] = None
    source_id: Optional[str] = None       # Which Source produced this memory
    source_type: Optional[str] = None     # phone | ip_camera | webcam | smart_glasses


# ---------------------------------------------------------------------------
# Chat response
# ---------------------------------------------------------------------------

class ChatResponse(BaseModel):
    answer: str
    confidence: str                       # low | medium | high
    sources: list[SourceMemory] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)
    conversation_id: str


# ---------------------------------------------------------------------------
# History
# ---------------------------------------------------------------------------

class ConversationTurnOut(BaseModel):
    role: str                             # user | assistant
    content: str
    timestamp: str
    memory_ids_used: list[str] = Field(default_factory=list)


class ConversationHistoryOut(BaseModel):
    conversation_id: str
    turns: list[ConversationTurnOut]
    total: int


# ---------------------------------------------------------------------------
# Live session (WebSocket)
# ---------------------------------------------------------------------------

class LiveSessionState(BaseModel):
    """Payload for {type: "session_state"} server→client message."""
    is_live: bool
    primary_source_id: Optional[str] = None
    conversation_is_live: bool = False    # true when switch_on, false when switch_off
    started_at: Optional[str] = None
