"""요청 속도 제한(Rate Limiting) 모듈 — SlowAPI.

- API 남용·브루트포스·모델 서비스 거부(Model DoS) 방어 (AI 보안 안내서 3.4.2, 2.4.4).
- Redis 가 있으면 분산 저장소(여러 Cloud Run 인스턴스 공유), 없으면 메모리 저장소를 씁니다.
- 키 함수: 인증된 호출자(principal)가 있으면 그 단위로, 없으면 IP 단위로 제한합니다.
"""

from __future__ import annotations

import hashlib
import logging

from slowapi import Limiter
from slowapi.util import get_remote_address
from starlette.requests import Request

from app.core.config import get_settings

logger = logging.getLogger(__name__)


def principal_or_ip(request: Request) -> str:
    """Rate limit 키를 계산합니다.

    Args:
        request: 현재 요청.

    Returns:
        ``user:<sub>`` / ``svc:<sub>`` / ``ip:<addr>`` 형식 문자열.
    """
    try:
        principal = getattr(request.state, "principal", None)
        if principal is not None:
            prefix = "svc" if principal.kind == "service" else "user"
            return f"{prefix}:{principal.subject}"
        auth = request.headers.get("authorization", "")
        api_key = request.headers.get("x-api-key")
        if api_key:
            return f"key:{hashlib.sha256(api_key.encode()).hexdigest()[:16]}"
        if auth.lower().startswith("bearer "):
            return f"tok:{hashlib.sha256(auth.encode()).hexdigest()[:16]}"
        return f"ip:{get_remote_address(request)}"
    except Exception:
        logger.exception("rate limit 키 계산 실패 — IP 기준으로 대체")
        return f"ip:{get_remote_address(request)}"


def _storage_uri() -> str:
    """Redis 연결이 가능하면 Redis, 아니면 메모리 저장소 URI 를 반환합니다."""
    settings = get_settings()
    if settings.redis_url and settings.env != "test":
        try:
            import redis

            redis.Redis.from_url(settings.redis_url, socket_connect_timeout=0.5).ping()
            return settings.redis_url
        except Exception:
            logger.warning("Redis 미연결 — rate limit 을 메모리 저장소로 운영합니다(단일 인스턴스 한정).")
    return "memory://"


_STORAGE_URI = _storage_uri()
limiter = Limiter(
    key_func=principal_or_ip,
    default_limits=[get_settings().rate_limit_default],
    storage_uri=_STORAGE_URI,
    # Redis 가 실행 중에 꺼져도 모든 API 가 500 이 되지 않도록: 메모리 저장소로 잠시 넘어가 제한을 계속하고,
    # Redis 가 돌아오면 다시 씁니다(「연동 상태」 점검도 Redis 가 꺼진 상태에서 원인을 알려 줄 수 있어야 함).
    in_memory_fallback_enabled=True,
    swallow_errors=True,
    storage_options={"socket_connect_timeout": 1, "socket_timeout": 1} if _STORAGE_URI.startswith("redis") else {},
    headers_enabled=False,
)
