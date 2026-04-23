"""Email notification service using Resend API.

Adapted from ThirdEye/backend/services/email_service_resend.py.
Key V2 changes:
  - Branding updated to "Third Eye"
  - Per-user recipient (user.email) — no global EMAIL_RECIPIENT
  - send_alert() replaces send_critical_alert() / send_summary_email()
  - Uses settings.resend_api_key (lowercase) and settings.email_sender
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any

import resend
from loguru import logger

from backend.config import settings


def _is_enabled() -> bool:
    return bool(settings.resend_api_key)


def _configure() -> None:
    resend.api_key = settings.resend_api_key


# ---------------------------------------------------------------------------
# HTML builder
# ---------------------------------------------------------------------------

def _build_html(
    severity: str,
    title: str,
    message: str,
    timestamp: str,
    source_id: str | None = None,
    confidence: int | None = None,
    detected_objects: list[str] | None = None,
    frame_base64: str | None = None,
) -> str:
    sev_emoji = {"CRITICAL": "🚨", "WARNING": "⚠️", "INFO": "ℹ️"}.get(severity, "ℹ️")
    sev_color = {"CRITICAL": "#dc3545", "WARNING": "#fd7e14", "INFO": "#17a2b8"}.get(severity, "#17a2b8")

    try:
        dt = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
        time_str = dt.strftime("%B %d, %Y at %I:%M %p")
    except Exception:
        time_str = datetime.utcnow().strftime("%B %d, %Y at %I:%M %p")

    source_badge = (
        f'<span class="camera-badge">Source: {source_id}</span>' if source_id else ""
    )
    conf_badge = (
        f'<span class="confidence-badge">{confidence}% confidence</span>'
        if confidence is not None
        else ""
    )

    objects_html = ""
    if detected_objects:
        badges = [
            f'<span style="display:inline-block;padding:4px 12px;'
            f'background:rgba(34,197,94,0.2);color:#22c55e;border-radius:12px;'
            f'font-size:12px;margin:4px 4px 4px 0;'
            f'border:1px solid rgba(34,197,94,0.3);">{obj}</span>'
            for obj in detected_objects
        ]
        objects_html = f'<div style="margin-top:16px;">{"".join(badges)}</div>'

    image_html = ""
    if frame_base64:
        image_html = f"""
        <div style="margin-top:20px;border-radius:8px;overflow:hidden;
                    border:1px solid #374151;background:#111827;">
            <img src="data:image/jpeg;base64,{frame_base64}"
                 alt="Event Frame"
                 style="width:100%;max-height:400px;object-fit:contain;display:block;" />
            <div style="padding:8px;background:#1f2937;text-align:center;
                        font-size:12px;color:#9ca3af;">
                📷 Supporting Evidence
            </div>
        </div>
        """

    return f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <style>
        body{{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Arial,sans-serif;
              line-height:1.6;color:#e5e7eb;background:#0f172a;margin:0;padding:20px;}}
        .container{{max-width:600px;margin:0 auto;background:#1e293b;border-radius:8px;
                    box-shadow:0 4px 12px rgba(0,0,0,.3);border-left:4px solid {sev_color};}}
        .header{{padding:20px 24px;border-bottom:1px solid #334155;}}
        .severity-badge{{display:inline-block;padding:4px 12px;
                         background:{sev_color}33;color:{sev_color};
                         border-radius:4px;font-size:12px;font-weight:600;margin-bottom:8px;}}
        .meta-badges{{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:12px;}}
        .confidence-badge{{display:inline-block;padding:4px 10px;
                           background:rgba(59,130,246,.3);color:#60a5fa;
                           border-radius:4px;font-size:11px;}}
        .camera-badge{{display:inline-block;font-size:12px;color:#9ca3af;}}
        .title{{margin:0;font-size:18px;font-weight:600;color:#f3f4f6;}}
        .content{{padding:20px 24px;}}
        .message{{font-size:14px;line-height:1.7;color:#d1d5db;white-space:pre-line;margin:0;}}
        .meta{{margin-top:20px;padding-top:16px;border-top:1px solid #334155;
               color:#9ca3af;font-size:13px;}}
        .meta-item{{margin:6px 0;}}
        .footer{{padding:16px 24px;background:#0f172a;border-radius:0 0 8px 8px;
                 text-align:center;color:#6b7280;font-size:12px;border-top:1px solid #334155;}}
    </style>
</head>
<body>
    <div class="container">
        <div class="header">
            <div class="meta-badges">
                <span class="severity-badge">{sev_emoji} {severity}</span>
                {source_badge}
                {conf_badge}
            </div>
            <h1 class="title">{title}</h1>
        </div>
        <div class="content">
            <div class="message">{message}</div>
            {objects_html}
            {image_html}
            <div class="meta">
                <div class="meta-item">🕐 <strong>Time:</strong> {time_str}</div>
            </div>
        </div>
        <div class="footer">Third Eye — Ambient Intelligence Platform</div>
    </div>
</body>
</html>"""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def send_alert(
    recipient_email: str,
    severity: str,
    title: str,
    message: str,
    timestamp: str | None = None,
    source_id: str | None = None,
    confidence: int | None = None,
    detected_objects: list[str] | None = None,
    frame_base64: str | None = None,
) -> bool:
    """
    Send an alert email to the given user email via Resend.
    Only fires when severity is WARNING or CRITICAL.
    Returns True on success.
    """
    if not _is_enabled():
        logger.debug("email_service: Resend not configured — skipping alert email")
        return False

    if severity not in ("CRITICAL", "WARNING"):
        return False

    _configure()
    ts = timestamp or datetime.utcnow().isoformat()
    sev_emoji = {"CRITICAL": "🚨", "WARNING": "⚠️"}.get(severity, "⚠️")
    html = _build_html(
        severity=severity,
        title=title,
        message=message,
        timestamp=ts,
        source_id=source_id,
        confidence=confidence,
        detected_objects=detected_objects,
        frame_base64=frame_base64,
    )

    params: dict[str, Any] = {
        "from": settings.email_sender,
        "to": [recipient_email],
        "subject": f"{sev_emoji} {severity}: {title}",
        "html": html,
    }

    try:
        await asyncio.to_thread(resend.Emails.send, params)
        logger.info("email_service: alert sent to {} — {}", recipient_email, title)
        return True
    except Exception as exc:
        logger.error("email_service: send failed: {}", exc)
        return False


async def send_alert_email(
    recipient_email: str,
    severity: str,
    title: str,
    message: str,
    timestamp: str | None = None,
    source_id: str | None = None,
    confidence: int | None = None,
    detected_objects: list[str] | None = None,
    frame_base64: str | None = None,
) -> bool:
    """Alias for send_alert() used by monitoring_graph.alert_node."""
    return await send_alert(
        recipient_email=recipient_email,
        severity=severity,
        title=title,
        message=message,
        timestamp=timestamp,
        source_id=source_id,
        confidence=confidence,
        detected_objects=detected_objects,
        frame_base64=frame_base64,
    )
