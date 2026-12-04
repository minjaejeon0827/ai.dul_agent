"""「연동 상태」 점검 응답 스키마.

비밀값(키·비밀번호·접속 URL)은 어떤 필드에도 넣지 않습니다. 키는 '설정됨/비어 있음'만 알려 줍니다.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

# ok=연결됨, warn=동작은 하지만 확인 필요, error=끊김·실패, off=사용 안 함(설정 전)
CheckStatus = Literal["ok", "warn", "error", "off"]


class SubCheck(BaseModel):
    """구성 요소 안의 세부 점검 한 줄(예: Celery 의 브로커·워커, MCP 의 stdio·HTTP)."""

    label: str
    status: CheckStatus
    summary: str


class ComponentCheck(BaseModel):
    """서버 구성 요소 하나의 점검 결과."""

    id: Literal["fastapi", "database", "redis", "celery", "mcp", "crawler"]
    name: str
    status: CheckStatus
    summary: str = Field(description="한 줄 결과(사람이 읽는 문장)")
    hint: str | None = Field(default=None, description="고치는 방법(문제가 있을 때만)")
    latency_ms: float | None = None
    facts: dict[str, Any] = Field(default_factory=dict, description="비밀값이 아닌 참고 정보")
    checks: list[SubCheck] = Field(default_factory=list, description="세부 점검")


class SourceCheck(BaseModel):
    """Open API 소스 하나의 실제 호출 결과."""

    source: str
    title: str
    status: CheckStatus
    summary: str
    code: str | None = Field(default=None, description="실패 시 오류 코드(UPSTREAM_AUTH 등)")
    items: int | None = None
    latency_ms: float | None = None


class KeyCheck(BaseModel):
    """인증키 하나(.env 변수 하나)와 그 키를 쓰는 소스들의 점검 결과."""

    env: str = Field(description=".env 변수 이름")
    name: str
    configured: bool
    status: CheckStatus
    summary: str
    hint: str | None = None
    sources: list[SourceCheck] = Field(default_factory=list)


class IntegrationReport(BaseModel):
    """「연동 상태」 전체 점검 결과."""

    overall: Literal["ok", "warn", "error"]
    checked_at: datetime
    duration_ms: float
    openapi_probed: bool
    counts: dict[str, int] = Field(description="상태별 개수(구성 요소 + 인증키)")
    components: list[ComponentCheck]
    openapi: list[KeyCheck]
