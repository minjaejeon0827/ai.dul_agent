"""인증 라우터 — OAuth2 Password 흐름으로 JWT 발급.

회원가입은 MVP 범위 밖이므로 운영자가 만든 계정(데모 계정)만 로그인합니다.
반복 로그인 실패 시 계정을 일시 잠급니다(시큐어코딩 가이드 "반복된 인증시도 제한 기능 부재" 대응)
+ SlowAPI 로 IP 당 분당 5회 제한.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import OAuth2PasswordRequestForm

from app.core.config import get_settings
from app.core.rate_limit import limiter
from app.core.security import (
    CurrentPrincipal,
    can_check_integrations,
    create_access_token,
    hash_password,
    verify_password,
)
from app.db.store import utcnow
from app.routers.deps import get_container
from app.schemas.common import TokenResponse
from app.services.container import Container

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# 존재하지 않는 계정에도 같은 시간 비용을 쓰기 위한 더미 해시(사용자 열거 공격 완화)
_DUMMY_HASH = hash_password("timing-equalizer-not-a-real-account")


@router.post("/token", response_model=TokenResponse, summary="로그인(JWT 발급)")
@limiter.limit(get_settings().rate_limit_login)
async def login(request: Request, form: Annotated[OAuth2PasswordRequestForm, Depends()],
                container: Annotated[Container, Depends(get_container)]) -> TokenResponse:
    """아이디·비밀번호를 검증하고 액세스 토큰을 발급합니다."""
    settings = container.settings
    username = form.username.strip()[:40]
    try:
        user = await container.store.arun("get_user", username)
        locked_until = user.get("locked_until") if user else None
        if isinstance(locked_until, str):
            locked_until = datetime.fromisoformat(locked_until)
        if locked_until and locked_until > utcnow():
            raise HTTPException(status.HTTP_423_LOCKED, "로그인 시도가 너무 많아 잠시 잠겼어요. 잠시 후 다시 시도해 주세요.")
        ok = verify_password(form.password, user["password_hash"] if user else _DUMMY_HASH)
        if not user or not ok or not user.get("is_active", 1):
            if user:
                await container.store.arun("record_login", username, False, settings.login_max_failures,
                                           settings.login_lock_minutes)
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "아이디 또는 비밀번호가 올바르지 않습니다.",
                                {"WWW-Authenticate": "Bearer"})
        await container.store.arun("record_login", username, True, settings.login_max_failures, settings.login_lock_minutes)
        token = create_access_token(username, settings)
        return TokenResponse(access_token=token, expires_in=settings.jwt_expire_minutes * 60)
    finally:
        logger.info("로그인 시도 처리 user=%s", username[:2] + "***")


@router.get("/me", summary="현재 호출자 확인")
async def me(principal: CurrentPrincipal, container: Annotated[Container, Depends(get_container)]) -> dict:
    """토큰·API 키로 인증된 주체 정보와, 화면에서 보여 줄 수 있는 기능."""
    return {"subject": principal.subject, "kind": principal.kind, "scopes": list(principal.scopes),
            "can_check_integrations": can_check_integrations(principal, container.settings)}
