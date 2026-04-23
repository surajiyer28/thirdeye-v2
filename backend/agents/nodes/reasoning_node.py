"""Reasoning Node — LangGraph node that uses Claude to decide whether to fire an alert.

Adapted from ThirdEye/backend/agents/reasoning_agent.py.

CRITICAL V2 FIX (most important change in this phase):
  The ThirdEye source kept observation history in `self.observation_history` —
  an instance variable on the ReasoningAgent class.  In V2 there is NO instance
  variable.  History is read EXCLUSIVELY from LangGraph state:
      state["observation_history"]["per_source"][source_id]
  This means every invocation is stateless and the same node object can safely
  process frames from different users / sources without cross-contamination.

Other V2 changes:
  - Model updated to "claude-haiku-4-5-20251001"
  - Cross-camera mode uses merged history from state["observation_history"]["merged"]
  - Prompts kept verbatim from ThirdEye ReasoningAgent
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime
from typing import Any

import anthropic
from loguru import logger

from backend.config import settings
from backend.shared.app_state import MonitoringState


# ---------------------------------------------------------------------------
# Module-level Anthropic client
# ---------------------------------------------------------------------------
_client: anthropic.AsyncAnthropic | None = None


def _get_client() -> anthropic.AsyncAnthropic:
    global _client
    if _client is None:
        _client = anthropic.AsyncAnthropic(api_key=settings.anthropic_api_key)
    return _client


# ---------------------------------------------------------------------------
# Prompt builder (kept verbatim from ThirdEye)
# ---------------------------------------------------------------------------

_SYSTEM_PROMPT = """You are an intelligent surveillance monitoring system that analyzes vision agent outputs to detect when specific user-requested events occur.

Your role:
1. Understand EXACTLY what the user is asking for
2. Analyze the PROGRESSION of observations from the vision agent
3. Detect when the user's specific condition/event has occurred
4. Provide HIGH CONFIDENCE alerts when conditions are met

Key principles:
- Focus on CHANGE and TEMPORAL PROGRESSION, not just static states
- If baseline had person and now has NO person → Person LEFT (HIGH confidence!)
- If user asks "when X leaves" and X is now absent → IMMEDIATE ALERT
- Analyze the SEQUENCE of observations to understand what happened
- Be DECISIVE - when the condition is clearly met, give 95%+ confidence

CRITICAL for "person leaves" queries:
- Baseline: Person present
- Current: No person visible
- Conclusion: Person has LEFT → 95%+ confidence, IMMEDIATE ALERT"""


def _build_observation_context(
    user_query: str,
    baseline_state: str | None,
    current_observation: dict[str, Any],
    previous_observations: list[dict[str, Any]],
) -> str:
    context = ""

    if baseline_state:
        context += f"BASELINE STATE (Initial):\n{baseline_state}\n\n"

    if previous_observations:
        context += "RECENT OBSERVATIONS (Chronological):\n"
        for i, obs in enumerate(previous_observations[-5:], 1):
            scene = obs.get("scene_description", "N/A")
            ts = obs.get("timestamp", "N/A")
            context += f"{i}. [{ts}] {scene}\n"
        context += "\n"

    context += (
        f"CURRENT OBSERVATION (Latest):\n"
        f"Timestamp: {current_observation.get('timestamp', 'N/A')}\n"
        f"Scene Description: {current_observation.get('scene_description', 'N/A')}\n"
        f"Detections: {current_observation.get('detections', [])}\n"
        f"Significance: {current_observation.get('significance', 0)}%\n"
        f"Activity: {current_observation.get('activity', 'N/A')}\n"
    )

    if "query_match" in current_observation:
        context += (
            f"\nVision Agent Assessment:\n"
            f"- Query Match: {current_observation.get('query_match', False)}\n"
            f"- Query Confidence: {current_observation.get('query_confidence', 0)}%\n"
            f"- Query Details: {current_observation.get('query_details', 'N/A')}\n"
            f"- Baseline Match: {current_observation.get('baseline_match', 'N/A')}\n"
            f"- Changes Detected: {current_observation.get('changes_detected', [])}\n"
        )

    return context


def _parse_claude_response(response_text: str) -> dict[str, Any]:
    text = response_text.strip()
    for prefix in ("```json", "```"):
        if text.startswith(prefix):
            text = text[len(prefix):]
    if text.endswith("```"):
        text = text[:-3]
    text = text.strip()

    try:
        result = json.loads(text)
    except json.JSONDecodeError as exc:
        result = {
            "event_occurred": "true" in response_text.lower() and "event_occurred" in response_text.lower(),
            "should_alert": "should_alert" in response_text.lower() and "true" in response_text.lower(),
            "confidence_percentage": 50,
            "reasoning": response_text[:500],
            "parse_error": str(exc),
        }

    result.setdefault("event_occurred", False)
    result.setdefault("should_alert", False)
    result.setdefault("confidence_percentage", 0)
    return result


# ---------------------------------------------------------------------------
# LangGraph node
# ---------------------------------------------------------------------------

async def reasoning_node(state: MonitoringState) -> MonitoringState:
    """Use Claude to reason over the vision output and decide whether to alert."""
    if state.get("skip"):
        return state

    current_analysis = state.get("current_analysis")
    if not current_analysis:
        return state

    task_state = state.get("task_state") or {}
    parsed_task = task_state.get("parsed_task") or {}
    user_query: str = parsed_task.get("target", "")
    source_id: str = state["source_id"]

    # -----------------------------------------------------------------------
    # CRITICAL V2 FIX: history comes from state, NOT from any instance variable
    # -----------------------------------------------------------------------
    observation_history = state.get("observation_history") or {}
    per_source_history: list[dict[str, Any]] = (
        observation_history.get("per_source", {}).get(source_id, [])
    )

    # For cross-camera tasks also use the merged timeline
    if state.get("is_cross_camera"):
        merged_history: list[dict[str, Any]] = observation_history.get("merged", [])
        # Combine merged + per-source and de-duplicate by timestamp
        seen_ts: set[str] = set()
        combined: list[dict[str, Any]] = []
        for obs in merged_history + per_source_history:
            ts = obs.get("timestamp", "")
            if ts not in seen_ts:
                seen_ts.add(ts)
                combined.append(obs)
        previous_observations = sorted(combined, key=lambda o: o.get("timestamp", ""))[-10:]
    else:
        previous_observations = per_source_history

    baseline_state: str | None = state.get("baseline_state")
    context = _build_observation_context(
        user_query,
        baseline_state,
        current_analysis,
        previous_observations,
    )

    user_prompt = f"""Analyze this surveillance scenario and determine if the user's query has been satisfied.

USER'S REQUEST: {user_query}

{context}

Analyze:
1. What is the user looking for? (Extract the key condition/event)
2. What was the baseline/initial state?
3. How has the scene progressed over recent observations?
4. Has the user's requested event/condition occurred?
5. What is your confidence that the query is satisfied?

Respond with JSON ONLY:
{{
  "query_understood": "Clear explanation of what user wants",
  "baseline_state_summary": "Summary of initial state",
  "current_state_summary": "Summary of current state",
  "progression_analysis": "How the scene has changed over time",
  "event_occurred": true/false,
  "confidence_percentage": 0-100,
  "reasoning": "Detailed explanation of why event occurred or not",
  "should_alert": true/false,
  "alert_priority": "CRITICAL|HIGH|MEDIUM|LOW",
  "alert_message": "Clear message for user if alert needed"
}}

CRITICAL: If user asked about "person leaving" and person was present but is now ABSENT, set:
- event_occurred: true
- confidence_percentage: 95
- should_alert: true
- alert_priority: "CRITICAL"
"""

    try:
        client = _get_client()
        response = await client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=2000,
            temperature=0.3,
            system=_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )

        response_text = response.content[0].text
        decision = _parse_claude_response(response_text)
        decision["timestamp"] = datetime.utcnow().isoformat()
        decision["model_used"] = "claude-haiku-4-5-20251001"

        # Determine alerting based on confidence thresholds in task
        confidence_cfg = parsed_task.get("confidence_config") or {}
        threshold = confidence_cfg.get("single_source_threshold", 0.7) * 100
        if state.get("is_cross_camera"):
            threshold = confidence_cfg.get("cross_source_threshold", 0.6) * 100

        should_alert = (
            decision.get("should_alert", False)
            and decision.get("confidence_percentage", 0) >= threshold
        )

        return {
            **state,
            "reasoning_result": decision,
            "should_alert": should_alert,
            "alert_data": decision if should_alert else None,
        }

    except Exception as exc:
        logger.error("reasoning_node error (source={}, task={}): {}", source_id, state.get("task_id"), exc)
        return {
            **state,
            "reasoning_result": {
                "error": str(exc),
                "event_occurred": False,
                "should_alert": False,
                "confidence_percentage": 0,
                "reasoning": f"Reasoning error: {exc}",
            },
            "should_alert": False,
            "alert_data": None,
        }
