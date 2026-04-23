"""Firebase FCM push notification service.

New in V2 — no ThirdEye equivalent.
Uses the `firebase-admin` SDK (already in requirements.txt).
FCM token is stored per-user in `users.fcm_token`.
"""
from __future__ import annotations

import asyncio
from typing import Any

from loguru import logger

_firebase_app = None
_firebase_available = False


def _init_firebase() -> bool:
    """Lazy-init Firebase Admin SDK.  Returns True when ready."""
    global _firebase_app, _firebase_available
    if _firebase_available:
        return True
    if _firebase_app is not None:
        return False     # Already tried and failed

    try:
        import firebase_admin  # type: ignore[import]
        from firebase_admin import credentials  # type: ignore[import]
        from backend.config import settings

        if not settings.firebase_credentials:
            logger.warning("push_service: FIREBASE_CREDENTIALS not configured — push disabled")
            return False

        cred = credentials.Certificate(settings.firebase_credentials)
        _firebase_app = firebase_admin.initialize_app(cred)
        _firebase_available = True
        logger.info("push_service: Firebase Admin SDK initialised")
        return True
    except Exception as exc:
        logger.warning("push_service: Firebase init failed — {}", exc)
        _firebase_app = "__failed__"   # Sentinel so we don't retry
        return False


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def send_push(
    fcm_token: str,
    title: str,
    body: str,
    data: dict[str, str] | None = None,
) -> bool:
    """
    Send a Firebase Cloud Messaging push notification.

    `data` values must be strings per FCM spec.
    Returns True on success.
    """
    if not fcm_token:
        return False

    if not _init_firebase():
        return False

    try:
        import firebase_admin.messaging as messaging  # type: ignore[import]

        msg = messaging.Message(
            notification=messaging.Notification(title=title, body=body),
            data=data or {},
            token=fcm_token,
        )
        response = await asyncio.to_thread(messaging.send, msg)
        logger.info("push_service: message sent — {}", response)
        return True
    except Exception as exc:
        logger.error("push_service: send failed — {}", exc)
        return False


async def send_alert_push(
    fcm_token: str,
    alert_id: str,
    severity: str,
    title: str,
    message: str,
) -> bool:
    """Convenience wrapper — send a monitoring alert as a push notification."""
    return await send_push(
        fcm_token=fcm_token,
        title=title,
        body=message,
        data={
            "alert_id": alert_id,
            "severity": severity,
            "type": "monitoring_alert",
        },
    )


async def dispatch_push(
    fcm_token: str | None,
    alert_id: str,
    severity: str,
    title: str,
    message: str,
) -> bool:
    """Entry point used by monitoring_graph.alert_node.

    Safely no-ops when the user has no FCM token registered.
    """
    if not fcm_token:
        return False
    return await send_alert_push(
        fcm_token=fcm_token,
        alert_id=alert_id,
        severity=severity,
        title=title,
        message=message,
    )
