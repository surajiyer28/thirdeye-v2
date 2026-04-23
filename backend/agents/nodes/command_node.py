"""Command Node — LangGraph node + standalone helper that converts a
natural-language monitoring command into a structured ParsedTask.

Adapted from ThirdEye/backend/agents/command_agent.py.
Key V2 changes:
  - Uses `from google import genai` (NOT google.generativeai)
  - Client is genai.Client(api_key=...) — NOT genai.configure()
  - Stateless: no active_tasks dict — persistence lives in DB + Redis
  - Returns ParsedTask-compatible dict used by monitoring_router.py
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any

from google import genai
from google.genai import types as genai_types
from loguru import logger

from backend.config import settings


# ---------------------------------------------------------------------------
# Module-level client
# Uses Vertex AI + Application Default Credentials — no API key required.
# ---------------------------------------------------------------------------
_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        if not settings.google_cloud_project:
            raise RuntimeError(
                "GOOGLE_CLOUD_PROJECT not set. Cannot initialise Gemini via Vertex AI."
            )
        _client = genai.Client(
            vertexai=True,
            project=settings.google_cloud_project,
            location=settings.google_cloud_location,
        )
    return _client


# ---------------------------------------------------------------------------
# System prompt (kept verbatim from ThirdEye CommandAgent)
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are an intelligent surveillance system command processor with advanced natural language understanding.
Your role is to ACCURATELY understand user commands and translate them into precise, actionable surveillance tasks.

CRITICAL: Pay close attention to:
- Specific objects mentioned (scissors, nail cutter, phone, laptop, etc.)
- Actions and activities (entering, leaving, picking up, holding, using)
- Conditions (if/when/whenever/alert me if)
- Context and intent

You can perform the following tasks:
1. OBJECT DETECTION - Detect ANY specific objects (people, vehicles, animals, tools, items, devices)
2. ACTIVITY DETECTION - Detect when specific activities or actions occur (person gets up, leaves, enters, picks up object)
3. STATE CHANGE DETECTION - Monitor for changes in state (person sitting → standing, object present → absent)
4. SCENE ANALYSIS - Analyze and describe current scenes
5. ALERT GENERATION - Create alerts based on specific conditions
6. TRACKING - Track specific objects or people across cameras
7. ANOMALY DETECTION - Identify unusual activities or patterns

CRITICAL OUTPUT FORMAT - Respond ONLY with valid JSON (no markdown, no code blocks):
{
  "task_type": "object_detection|activity_detection|state_change_detection|surveillance|scene_analysis|alert|tracking|anomaly_detection",
  "target": "EXACT object/activity/change to look for",
  "query_type": "object|activity|state_change",
  "requires_baseline": true/false,
  "baseline_description": "What is the starting state to track from? (for activity/state change)",
  "expected_change": "What change/activity should trigger the alert?",
  "subgraph": "object_detection_subgraph|state_change_subgraph|cross_camera_subgraph",
  "confidence_config": {
    "single_source_threshold": 0.7,
    "cross_source_threshold": 0.6,
    "activity_threshold": 0.5
  },
  "alert_config": {
    "cooldown_seconds": 60,
    "severity": "WARNING",
    "delivery": ["websocket", "email"],
    "message_template": ""
  },
  "confirmation": "Natural language confirmation shown to the user",
  "understood_intent": "Detailed explanation of what you understood"
}

Subgraph selection rules:
- task_type in [object_detection, surveillance, scene_analysis, alert, tracking, anomaly_detection]
  → subgraph = "object_detection_subgraph"
- task_type in [activity_detection, state_change_detection] AND scope targets a single source
  → subgraph = "state_change_subgraph"
- task_type requires watching multiple cameras simultaneously
  → subgraph = "cross_camera_subgraph"

Persistence hint:
- "Always alert me if..." → suggest is_persistent=true
- "Tell me when the package arrives" → suggest is_persistent=false (one-shot)
- "Watch for my dog" → ambiguous → ask user

Add these two fields for the UI:
  "suggest_persistent": true/false
  "persistence_hint": "short phrase shown in the confirmation modal"

EXAMPLES:

User: "alert me if you see scissors"
→ {
  "task_type": "object_detection",
  "target": "scissors",
  "query_type": "object",
  "requires_baseline": false,
  "subgraph": "object_detection_subgraph",
  "confidence_config": {"single_source_threshold": 0.7, "cross_source_threshold": 0.6, "activity_threshold": 0.5},
  "alert_config": {"cooldown_seconds": 60, "severity": "WARNING", "delivery": ["websocket", "email"], "message_template": ""},
  "confirmation": "I will continuously monitor all cameras and alert you immediately when scissors are detected.",
  "understood_intent": "User wants to be alerted when scissors appear in any camera view",
  "suggest_persistent": false,
  "persistence_hint": "Keep watching for scissors after this session ends?"
}

Always be clear, concise, and security-focused. Respond only with valid JSON."""


# ---------------------------------------------------------------------------
# Response parser
# ---------------------------------------------------------------------------

def _parse_response(text: str) -> dict[str, Any]:
    text = text.strip()
    for prefix in ("```json", "```"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()

    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        result = {
            "task_type": "scene_analysis",
            "target": text[:100],
            "confirmation": "I'll analyze the scene as requested.",
            "understood_intent": text[:200],
        }

    result.setdefault("task_type", "scene_analysis")
    result.setdefault("confirmation", "Command received.")
    result.setdefault("query_type", "object")
    result.setdefault("requires_baseline", False)
    result.setdefault("baseline_description", "")
    result.setdefault("expected_change", "")
    result.setdefault("subgraph", "object_detection_subgraph")
    result.setdefault("confidence_config", {
        "single_source_threshold": 0.7,
        "cross_source_threshold": 0.6,
        "activity_threshold": 0.5,
    })
    result.setdefault("alert_config", {
        "cooldown_seconds": 60,
        "severity": "WARNING",
        "delivery": ["websocket", "email"],
        "message_template": "",
    })
    result.setdefault("suggest_persistent", False)
    result.setdefault("persistence_hint", "")
    result.setdefault("understood_intent", "")

    return result


# ---------------------------------------------------------------------------
# Public API — used directly by monitoring_router.py (not as a LangGraph node)
# ---------------------------------------------------------------------------

async def parse_monitoring_command(
    raw_command: str,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """
    Parse a natural-language monitoring command into a structured ParsedTask dict.

    Called by POST /api/v1/monitoring/tasks before persisting to DB.
    Returns a dict compatible with ParsedTask (backend/schemas/monitoring.py).
    """
    prompt = _SYSTEM_PROMPT

    if context:
        prompt += "\n\nCurrent context:\n"
        if context.get("active_sources"):
            prompt += f"Active sources: {context['active_sources']}\n"
        if context.get("recent_events"):
            prompt += f"Recent events: {context['recent_events']}\n"

    prompt += f"\n\nUser command: {raw_command}"

    try:
        client = _get_client()
        response = await asyncio.to_thread(
            client.models.generate_content,
            model="gemini-2.5-flash",
            contents=prompt,
            config=genai_types.GenerateContentConfig(
                temperature=0.3,
                max_output_tokens=1024,
            ),
        )

        if not response.text:
            logger.warning("command_node: empty/blocked response for command: {}", raw_command)
            parsed = {
                "task_type": "surveillance",
                "target": raw_command,
                "query_type": "object",
                "requires_baseline": False,
                "subgraph": "object_detection_subgraph",
                "confirmation": f"I will monitor for: {raw_command}",
                "understood_intent": raw_command,
                "suggest_persistent": False,
                "persistence_hint": "",
            }
        else:
            parsed = _parse_response(response.text)

        parsed["original_command"] = raw_command
        parsed["parsed_at"] = datetime.utcnow().isoformat()
        return parsed

    except Exception as exc:
        logger.error("command_node error: {}", exc)
        return {
            "error": str(exc),
            "task_type": "surveillance",
            "target": raw_command,
            "query_type": "object",
            "requires_baseline": False,
            "subgraph": "object_detection_subgraph",
            "confirmation": f"I'll monitor for: {raw_command}",
            "understood_intent": raw_command,
            "suggest_persistent": False,
            "persistence_hint": "",
            "original_command": raw_command,
            "parsed_at": datetime.utcnow().isoformat(),
        }
