"""Third Eye V2 API gateway.

Phase 3 adds: monitoring, camera start/stop, alert & notification endpoints,
              WebSocket feeds (alerts / feed / monitoring).
Phase 4 adds: text chat + conversation history, Gemini Live WebSocket (/ws/live).
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from loguru import logger

from backend.config import settings
from backend.services.auth.router import router as auth_router
from backend.services.capture.sources_router import router as sources_router
from backend.services.capture.capture_router import router as capture_router
from backend.services.capture.privacy_router import router as privacy_router
from backend.services.memory.memory_router import router as memory_router
from backend.services.monitoring.monitoring_router import router as monitoring_router
from backend.services.notification.notification_router import router as notification_router
from backend.services.conversation.chat_router import router as chat_router
from backend.services.conversation.live_router import router as live_router
from backend.services.capture import camera_service
from backend.services.capture.capture_ws import capture_ws_handler
from backend.shared import websocket_manager
from backend.shared.redis_client import close_redis, get_redis


@asynccontextmanager
async def lifespan(app: FastAPI):
    client = get_redis()
    try:
        await client.ping()
        logger.info("Redis ping OK")
    except Exception as e:
        logger.warning("Redis ping failed at startup: {err}", err=e)

    yield

    # Gracefully stop all camera workers on shutdown
    await camera_service.stop_all_cameras()
    await close_redis()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Third Eye V2",
        description="Ambient intelligence platform — passive capture, live monitoring, memory-grounded conversation",
        version="2.0.0",
        debug=settings.debug,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Phase 1
    app.include_router(auth_router)
    app.include_router(sources_router)

    # Phase 2
    app.include_router(capture_router)
    app.include_router(privacy_router)
    app.include_router(memory_router)

    # Phase 3
    app.include_router(monitoring_router)
    app.include_router(notification_router)

    # Phase 4
    app.include_router(chat_router)
    app.include_router(live_router)

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok"}

    # /ws/monitoring mounted directly on the app (not on the monitoring
    # router) so it lands at /ws/monitoring rather than at
    # /api/v1/monitoring/ws/monitoring — same pattern as /ws/alerts and
    # /ws/feed on the notification router.
    @app.websocket("/ws/monitoring")
    async def monitoring_ws(
        websocket: WebSocket,
        token: str | None = None,
    ) -> None:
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

        await websocket_manager.connect(websocket, user_id, channel="monitoring")
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            websocket_manager.disconnect(websocket)

    # /ws/capture — client-driven live capture stream. Ingests video_frame +
    # audio_chunk messages from the phone/web client and fans them out to the
    # memory arm (RecallAI-style) and monitoring arm (ThirdEye-style). See
    # backend/services/capture/capture_ws.py and
    # backend/services/capture/capture_session_manager.py.
    app.add_api_websocket_route("/ws/capture", capture_ws_handler)

    return app


app = create_app()
