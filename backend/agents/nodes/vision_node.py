"""Vision Node — LangGraph node that calls Gemini Flash for frame analysis.

Adapted from ThirdEye/backend/agents/vision_agent.py.
Key V2 changes:
  - Uses `from google import genai` (NOT google.generativeai)
  - Client is genai.Client(api_key=...) — NOT genai.configure()
  - Stateless: no instance-level history; all context flows through state
  - Source capability guard: no-op when source has no video
"""
from __future__ import annotations

import asyncio
import base64
import json
from datetime import datetime
from io import BytesIO
from typing import Any

from google import genai
from google.genai import types as genai_types
from loguru import logger
from PIL import Image

from backend.config import settings
from backend.shared.app_state import MonitoringState


# ---------------------------------------------------------------------------
# Module-level client — one per process, shared across all calls
# Uses Vertex AI + Application Default Credentials (same as embedding_service.py)
# No API key required — set GOOGLE_CLOUD_PROJECT in .env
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
# Prompts (kept verbatim from ThirdEye VisionAgent)
# ---------------------------------------------------------------------------

_BASE_SYSTEM_PROMPT = """You are an intelligent surveillance analysis system. Analyze frames and provide detailed object detection.

CRITICAL: Always respond with VALID JSON ONLY. No markdown, no code blocks, just pure JSON.

Detect ALL objects including:
- People (number of people, actions, clothing)
- Objects (phones, laptops, bags, tools, scissors, nail cutters, keys, etc.)
- Furniture and environment
- Actions and activities

Response format (PURE JSON):
{
  "timestamp": "2024-01-01T12:00:00",
  "scene_description": "Brief description of the scene",
  "detections": [
    {
      "object_type": "object",
      "label": "nail cutter",
      "confidence": 0.95,
      "location": "center of frame, on desk",
      "attributes": ["metal", "small"]
    }
  ],
  "activity": "what is happening",
  "significance": 60,
  "changes": "what changed",
  "alerts": []
}

Be specific about objects. If you see a nail cutter, phone, or any tool - LIST IT in detections."""


def _build_prompt(
    user_query: str | None,
    previous_context: str | None,
    baseline_present: bool,
) -> str:
    prompt = _BASE_SYSTEM_PROMPT

    if previous_context and not baseline_present:
        prompt += f"\n\nPrevious context: {previous_context}"

    if user_query:
        if previous_context and baseline_present:
            prompt += f"""

🎯 CRITICAL STATE CHANGE DETECTION (HIGH PRIORITY):
The user asked: "{user_query}"

{previous_context}

IMPORTANT - Compare current frame to BASELINE state:
1. What has CHANGED from the baseline?
2. Did the expected activity/state change occur?
3. Is the condition the user is waiting for now TRUE?

KEY DETECTION RULES:
- If baseline had "person sitting" and now there's NO person → Person LEFT (HIGH confidence match!)
- If baseline had "person present" and now frame is EMPTY → Person DEPARTED (HIGH confidence match!)
- If baseline had object and now it's GONE → Object REMOVED (HIGH confidence match!)
- Empty room AFTER person was there = SUCCESSFUL DEPARTURE (90%+ confidence!)

CRITICAL: An EMPTY scene when person was there before IS A MATCH for "person leaves"!

RESPOND WITH THESE EXTRA FIELDS:
- "state_analysis": "Current state of the scene"
- "baseline_match": true/false (does it still match the baseline, or has it changed?)
- "query_match": true/false (did the user's expected change/activity happen?)
- "query_confidence": 0-100 (MUST BE HIGH 80-95% if person left when they were sitting before!)
- "query_details": "Detailed explanation of what changed and if it matches the query"
- "changes_detected": ["list of changes from baseline"]
- "person_present": true/false (is there a person in current frame?)
- "person_was_present_in_baseline": true/false (was person in baseline?)

USER'S EXPECTED CHANGE: {user_query}

CRITICAL LOGIC:
If baseline had person AND current frame has NO person → query_match=TRUE, query_confidence=90%+
If person was sitting and now chair is empty → query_match=TRUE, query_confidence=90%+
The ABSENCE of person (when they were present) IS THE KEY CHANGE!
"""
        else:
            prompt += f"""

🎯 CRITICAL USER QUERY (HIGH PRIORITY):
The user is looking for: "{user_query}"

ANALYZE THE QUERY TYPE:
- Is this about DETECTING AN OBJECT? (e.g., "find scissors")
- Is this about DETECTING ACTIVITY/CHANGE? (e.g., "when person gets up")

RESPOND WITH THESE EXTRA FIELDS:
- "query_type": "object_detection" OR "activity_detection" OR "state_change_detection"
- "current_state": "Describe the current state/scene in detail"
- "baseline_established": true/false (is this the baseline state to track from?)
- "query_match": true/false (is the query condition met in THIS frame?)
- "query_confidence": 0-100 (confidence the query is satisfied)
- "query_details": "Detailed explanation"

For ACTIVITY/STATE CHANGE queries (like "when person gets up and leaves"):
- Describe the CURRENT STATE thoroughly including ALL people present
- Count people: "1 person sitting", "2 people standing", "0 people (empty)"
- This may be the BASELINE to compare future frames against
- Set baseline_established=true if this looks like the starting condition
- CRITICAL: If query mentions "leaves" or "moves out", note the PRESENCE of people/objects

For OBJECT DETECTION queries:
- Just look for the specific object
- Set query_match=true if found

CRITICAL DETECTION LOGIC FOR "PERSON LEAVES" QUERIES:
- Baseline: "Person sitting in chair" (person_count: 1)
- Current: "Empty chair, no person" (person_count: 0)
- Result: Person LEFT → query_match=TRUE, confidence=90%+
"""

    return prompt


# ---------------------------------------------------------------------------
# Response parser
# ---------------------------------------------------------------------------

def _parse_response(response_text: str) -> dict[str, Any]:
    text = response_text.strip()
    for prefix in ("```json", "```"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()

    if not text.startswith("{"):
        start, end = text.find("{"), text.rfind("}")
        if start != -1 and end != -1:
            text = text[start:end + 1]

    try:
        result = json.loads(text)
    except json.JSONDecodeError:
        result = {
            "scene_description": response_text[:500],
            "significance": 50,
            "detections": [],
            "activity": response_text[:200],
            "changes": "",
            "alerts": [],
        }

    result.setdefault("scene_description", text[:200] if len(text) < 500 else "Scene analysis")
    result.setdefault("significance", 50)
    if not isinstance(result.get("detections"), list):
        result["detections"] = []
    if not isinstance(result.get("alerts"), list):
        result["alerts"] = []
    result.setdefault("activity", result.get("scene_description", "")[:100])

    return result


# ---------------------------------------------------------------------------
# LangGraph node
# ---------------------------------------------------------------------------

async def vision_node(state: MonitoringState) -> MonitoringState:
    """Analyse the current frame and update state with the vision result.

    Cost-control shortcut: if state already carries a `current_analysis`
    (the caller pre-ran vision and shared the result across N active tasks
    on the same frame), skip the Gemini call entirely. The caller sets this
    by passing `current_analysis` in the initial MonitoringState.
    """
    if state.get("current_analysis") and not state.get("current_analysis", {}).get("error"):
        return state

    if not state.get("source_capabilities", {}).get("has_video"):
        logger.debug("vision_node: source {} has no video — skipping", state["source_id"])
        return state

    if state.get("skip"):
        return state

    frame_b64 = state.get("frame_b64")
    if not frame_b64:
        logger.warning("vision_node: no frame_b64 in state for source {}", state["source_id"])
        return state

    task_state = state.get("task_state") or {}
    parsed_task = task_state.get("parsed_task") or {}
    user_query = parsed_task.get("target")
    baseline_state_raw: str | None = state.get("baseline_state")

    # Build previous_context from baseline or last observation
    previous_context: str | None = None
    baseline_present = False
    if baseline_state_raw:
        previous_context = f"BASELINE:\n{baseline_state_raw}"
        baseline_present = True
    else:
        obs_history = (state.get("observation_history") or {}).get("per_source", {})
        history = obs_history.get(state["source_id"], [])
        if history:
            previous_context = history[-1].get("scene_description", "")[:200]

    prompt = _build_prompt(user_query, previous_context, baseline_present)

    try:
        # Decode base64 → PIL Image
        img_bytes = base64.b64decode(frame_b64)
        pil_image = Image.open(BytesIO(img_bytes)).convert("RGB")

        # Re-encode as JPEG bytes for the Gemini API
        buf = BytesIO()
        pil_image.save(buf, format="JPEG")
        img_bytes_jpeg = buf.getvalue()

        client = _get_client()

        response = await asyncio.to_thread(
            client.models.generate_content,
            model="gemini-2.5-flash",
            contents=[
                genai_types.Part.from_bytes(data=img_bytes_jpeg, mime_type="image/jpeg"),
                prompt,
            ],
        )

        analysis = _parse_response(response.text)
        analysis["source_id"] = state["source_id"]
        analysis["timestamp"] = datetime.utcnow().isoformat()

        return {**state, "current_analysis": analysis}

    except Exception as exc:
        logger.error("vision_node error (source={}): {}", state["source_id"], exc)
        return {
            **state,
            "current_analysis": {
                "error": str(exc),
                "source_id": state["source_id"],
                "timestamp": datetime.utcnow().isoformat(),
                "scene_description": "Vision analysis failed",
                "significance": 0,
                "detections": [],
                "alerts": [],
            },
        }
