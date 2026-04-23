"""Notification + Alert router — Section 7.6 / 8.2 endpoints.

Handles:
  Alerts:          GET/POST/DELETE on /api/v1/alerts
  Notifications:   GET/POST on /api/v1/notifications (proactive, from Notification table)
  WebSocket feeds: /ws/alerts and /ws/feed (live camera + analysis stream)
"""
from __future__ import annotations

from datetime import datetime, timezone

from loguru import logger

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from backend.database import get_db
from backend.models.alert import Alert
from backend.models.notification import Notification
from backend.models.user import User
from backend.schemas.alert import (
    AlertListOut,
    AlertOut,
    NotificationListOut,
    NotificationOut,
    UnreadCountOut,
)
from backend.services.auth.dependencies import get_current_active_user
from backend.shared import websocket_manager

router = APIRouter(tags=["alerts & notifications"])


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------

@router.get("/api/v1/alerts", response_model=AlertListOut)
async def list_alerts(
    page: int = 1,
    page_size: int = 20,
    unread_only: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> AlertListOut:
    stmt = select(Alert).where(
        Alert.user_id == current_user.id,
        Alert.is_dismissed.is_(False),
    )
    if unread_only:
        stmt = stmt.where(Alert.is_read.is_(False))
    stmt = stmt.order_by(Alert.created_at.desc())

    count_result = await db.execute(
        select(func.count()).select_from(stmt.subquery())
    )
    total = count_result.scalar_one()

    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(stmt)
    alerts = result.scalars().all()

    return AlertListOut(alerts=list(alerts), total=total)


@router.get("/api/v1/alerts/unread-count", response_model=UnreadCountOut)
async def unread_count(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> UnreadCountOut:
    result = await db.execute(
        select(func.count()).where(
            Alert.user_id == current_user.id,
            Alert.is_read.is_(False),
            Alert.is_dismissed.is_(False),
        )
    )
    return UnreadCountOut(unread=result.scalar_one())


@router.post("/api/v1/alerts/{alert_id}/acknowledge", response_model=AlertOut)
async def acknowledge_alert(
    alert_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> Alert:
    """Mark the alert as read + acknowledged.

    Returns the full updated Alert row (not the old AcknowledgeResponse
    shape) so the frontend's useAlerts hook can replace the card in
    place without a separate refetch.
    """
    result = await db.execute(
        select(Alert).where(Alert.id == alert_id, Alert.user_id == current_user.id)
    )
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    now = datetime.now(timezone.utc)
    alert.is_read = True
    alert.acknowledged_at = now
    await db.commit()
    await db.refresh(alert)
    return alert


@router.post("/api/v1/alerts/{alert_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_alert(
    alert_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> None:
    result = await db.execute(
        select(Alert).where(Alert.id == alert_id, Alert.user_id == current_user.id)
    )
    alert = result.scalar_one_or_none()
    if not alert:
        raise HTTPException(status_code=404, detail="Alert not found")

    alert.is_dismissed = True
    alert.is_read = True
    await db.commit()


@router.delete("/api/v1/alerts/clear-all", status_code=status.HTTP_204_NO_CONTENT)
async def clear_all_alerts(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> None:
    await db.execute(
        update(Alert)
        .where(Alert.user_id == current_user.id)
        .values(is_dismissed=True, is_read=True)
    )
    await db.commit()


# Dev-only: synthetic alert so the UI + WS plumbing can be exercised
# without a real vision match. Guarded by DEBUG.
@router.post("/api/v1/alerts/__test", response_model=AlertOut)
async def create_test_alert(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> Alert:
    from backend.config import settings
    from backend.shared.websocket_manager import broadcast_alert

    if not settings.debug:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Not found"
        )
    alert = Alert(
        user_id=current_user.id,
        task_id=None,
        source_id=None,
        severity="INFO",
        title="Synthetic test alert",
        message="This is a synthetic alert for wiring verification.",
        detected_objects=["test"],
    )
    db.add(alert)
    await db.commit()
    await db.refresh(alert)
    # Send the full Alert shape (matching the frontend's Alert interface) so
    # useAlerts can render thumbnails + chips live without a refetch.
    from backend.agents.monitoring_graph import _alert_to_dict
    await broadcast_alert(current_user.id, _alert_to_dict(alert, current_user.id))

    # W8: also exercise the push fan-out path so __test mirrors the full
    # alert_node dispatch chain. If the user has no fcm_token, or Firebase
    # creds are unset, dispatch_push no-ops cleanly.
    try:
        from backend.services.notification import push_service

        await push_service.dispatch_push(
            fcm_token=current_user.fcm_token,
            alert_id=str(alert.id),
            severity=alert.severity,
            title=alert.title,
            message=alert.message,
        )
    except Exception as exc:  # pragma: no cover — push failures never bubble
        logger.warning("__test alert: push dispatch failed — {}", exc)

    return alert


# ---------------------------------------------------------------------------
# Proactive Notifications
# ---------------------------------------------------------------------------

@router.get("/api/v1/notifications", response_model=NotificationListOut)
async def list_notifications(
    page: int = 1,
    page_size: int = 20,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> NotificationListOut:
    stmt = (
        select(Notification)
        .where(Notification.user_id == current_user.id)
        .order_by(Notification.created_at.desc())
    )

    count_result = await db.execute(
        select(func.count()).select_from(stmt.subquery())
    )
    total = count_result.scalar_one()

    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(stmt)
    notifications = result.scalars().all()

    return NotificationListOut(notifications=list(notifications), total=total)


@router.post("/api/v1/notifications/{notification_id}/dismiss", status_code=status.HTTP_204_NO_CONTENT)
async def dismiss_notification(
    notification_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> None:
    result = await db.execute(
        select(Notification).where(
            Notification.id == notification_id,
            Notification.user_id == current_user.id,
        )
    )
    notif = result.scalar_one_or_none()
    if not notif:
        raise HTTPException(status_code=404, detail="Notification not found")

    notif.is_read = True
    await db.commit()


# ---------------------------------------------------------------------------
# WebSocket — alerts stream
# ---------------------------------------------------------------------------

@router.websocket("/ws/alerts")
async def alerts_ws(
    websocket: WebSocket,
    token: str | None = None,
) -> None:
    """Real-time alerts WebSocket.  Pass ?token=<JWT>."""
    from backend.services.auth.auth import decode_token
    import jwt as pyjwt

    if not token:
        await websocket.close(code=4001)
        return

    try:
        payload = decode_token(token)
        user_id: str = payload["sub"]
    except (pyjwt.PyJWTError, KeyError):
        await websocket.close(code=4001)
        return

    await websocket_manager.connect(websocket, user_id, channel="alerts")

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        websocket_manager.disconnect(websocket)


# ---------------------------------------------------------------------------
# WebSocket — live feed (frames + analysis)
# ---------------------------------------------------------------------------

@router.websocket("/ws/feed")
async def feed_ws(
    websocket: WebSocket,
    token: str | None = None,
) -> None:
    """Live camera feed WebSocket.  Pass ?token=<JWT>."""
    from backend.services.auth.auth import decode_token
    import jwt as pyjwt

    if not token:
        await websocket.close(code=4001)
        return

    try:
        payload = decode_token(token)
        user_id: str = payload["sub"]
    except (pyjwt.PyJWTError, KeyError):
        await websocket.close(code=4001)
        return

    await websocket_manager.connect(websocket, user_id, channel="feed")

    try:
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        websocket_manager.disconnect(websocket)
