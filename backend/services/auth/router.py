"""Auth endpoints: signup, login, verify-email, me, resend-verify, logout.

Email verification delivery is stubbed for Phase 1. Resend wiring lands in
Phase 3 along with the notification service.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, status
from loguru import logger
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.config import settings
from backend.database import get_db
from backend.models.user import User
from backend.schemas.auth import (
    FcmTokenRegister,
    ResendVerificationRequest,
    Token,
    UserCreate,
    UserLogin,
    UserResponse,
)
from backend.services.auth.auth import (
    create_access_token,
    create_verification_token,
    get_password_hash,
    verify_password,
)
from backend.services.auth.dependencies import get_current_active_user

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def _log_verification_link(email: str, token: str) -> None:
    """Phase 1 stub — real Resend delivery comes in Phase 3."""
    link = f"{settings.frontend_url}/verify-email?token={token}"
    logger.info(
        "[email stub] Verification link for {email}: {link}",
        email=email,
        link=link,
    )


@router.post(
    "/signup",
    response_model=UserResponse,
    status_code=status.HTTP_201_CREATED,
)
async def signup(
    user_data: UserCreate,
    db: AsyncSession = Depends(get_db),
) -> User:
    existing = await db.execute(select(User).where(User.email == user_data.email))
    if existing.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email already registered",
        )

    verification_token = create_verification_token()
    verification_expires = datetime.now(timezone.utc) + timedelta(hours=24)

    new_user = User(
        email=user_data.email,
        hashed_password=get_password_hash(user_data.password),
        full_name=user_data.full_name,
        is_active=False,
        is_verified=False,
        verification_token=verification_token,
        verification_token_expires=verification_expires,
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    _log_verification_link(new_user.email, verification_token)
    logger.info("New user registered: {email}", email=new_user.email)
    return new_user


@router.post("/login", response_model=Token)
async def login(
    user_data: UserLogin,
    db: AsyncSession = Depends(get_db),
) -> Token:
    result = await db.execute(select(User).where(User.email == user_data.email))
    user = result.scalar_one_or_none()

    if user is None or not verify_password(user_data.password, user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Email not verified. Please check your email for verification link.",
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is inactive. Please contact support.",
        )

    user.last_login = datetime.now(timezone.utc)
    await db.commit()

    token = create_access_token(user_id=user.id, email=user.email)
    logger.info("User logged in: {email}", email=user.email)
    return Token(access_token=token)


@router.get("/verify-email")
async def verify_email(
    token: str,
    db: AsyncSession = Depends(get_db),
) -> dict:
    result = await db.execute(
        select(User).where(User.verification_token == token)
    )
    user = result.scalar_one_or_none()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid verification token",
        )
    if user.verification_token_expires and user.verification_token_expires < datetime.now(
        timezone.utc
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification token has expired. Please request a new one.",
        )

    user.is_verified = True
    user.is_active = True
    user.verification_token = None
    user.verification_token_expires = None
    await db.commit()
    logger.info("User email verified: {email}", email=user.email)
    return {"message": "Email verified successfully! You can now login."}


@router.get("/me", response_model=UserResponse)
async def me(current_user: User = Depends(get_current_active_user)) -> User:
    return current_user


@router.post("/resend-verify")
async def resend_verification(
    request: ResendVerificationRequest,
    db: AsyncSession = Depends(get_db),
) -> dict:
    result = await db.execute(select(User).where(User.email == request.email))
    user = result.scalar_one_or_none()

    if user is None:
        return {"message": "If the email exists, a verification link has been sent."}

    if user.is_verified:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email is already verified",
        )

    verification_token = create_verification_token()
    verification_expires = datetime.now(timezone.utc) + timedelta(hours=24)
    user.verification_token = verification_token
    user.verification_token_expires = verification_expires
    await db.commit()

    _log_verification_link(user.email, verification_token)
    return {"message": "Verification email sent. Please check your inbox."}


@router.post("/logout")
async def logout(
    current_user: User = Depends(get_current_active_user),
) -> dict:
    # JWTs are stateless. When we introduce active-session tracking in Redis
    # (Phase 3+), this endpoint will invalidate that session. For Phase 1 it's
    # a no-op the client uses to drop its stored token.
    logger.info("User logged out: {email}", email=current_user.email)
    return {"message": "Logged out"}


# ---------------------------------------------------------------------------
# FCM token registration (W8 — Flow F9)
# ---------------------------------------------------------------------------

@router.post("/fcm-token")
async def register_fcm_token(
    body: FcmTokenRegister,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> dict:
    """Store the caller's current FCM token on their user row.

    The ``users.fcm_token`` column holds a single token, so repeated calls
    simply overwrite the previous value — multi-device push is deferred.
    Only the first 12 chars of the token are ever logged.
    """
    current_user.fcm_token = body.token
    await db.commit()
    logger.info(
        "fcm_token registered: user={} platform={} token_prefix={}…",
        current_user.id,
        body.platform,
        body.token[:12],
    )
    return {"ok": True}


@router.delete("/fcm-token", status_code=status.HTTP_204_NO_CONTENT)
async def clear_fcm_token(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_active_user),
) -> None:
    """Clear the caller's FCM token (called from the client on logout).

    Idempotent — clearing an already-null token returns 204 and logs once.
    """
    had_token = bool(current_user.fcm_token)
    prefix = (current_user.fcm_token or "")[:12]
    current_user.fcm_token = None
    await db.commit()
    logger.info(
        "fcm_token cleared: user={} had_token={} prev_prefix={}…",
        current_user.id,
        had_token,
        prefix,
    )
