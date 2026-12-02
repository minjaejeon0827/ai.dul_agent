"""MCP 서버 설정.

아이들 에이전트 MCP 서버는 백엔드 REST API 앞에 놓이는 얇은 프록시(Facade)입니다.
LLM·DB 에 직접 접근하지 않고, 서비스 API 키(X-API-Key)로 백엔드를 호출하므로
가드·속도 제한·감사 로그가 웹 화면과 똑같이 적용됩니다.

환경 변수 접두사: ``AIDUL_MCP_``
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger(__name__)


class MCPSettings(BaseSettings):
    """MCP 서버 실행 설정."""

    model_config = SettingsConfigDict(env_prefix="AIDUL_MCP_", env_file=".env", extra="ignore")

    api_base_url: str = "http://127.0.0.1:8000"
    api_key: SecretStr = SecretStr("")
    timeout_seconds: float = Field(default=20.0, ge=1.0, le=120.0)
    max_retries: int = Field(default=2, ge=0, le=5)

    transport: Literal["stdio", "streamable-http"] = "stdio"
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1024, le=65535)
    # streamable-http 로 외부에 열 때 필요한 Bearer 토큰(콤마 구분). 비어 있으면 로컬(127.0.0.1)에서만 허용.
    access_tokens: SecretStr = SecretStr("")
    public_url: str = "http://127.0.0.1:8765"

    # 그림 파일을 경로로 받을 때 허용하는 디렉터리(그 밖의 경로는 거부 — 임의 파일 읽기 방지)
    image_dir: Path | None = None
    max_image_bytes: int = Field(default=5 * 1024 * 1024, ge=1024)

    @field_validator("api_base_url")
    @classmethod
    def _strip_slash(cls, value: str) -> str:
        """끝의 슬래시를 제거하고 http(s) 스킴만 허용합니다."""
        try:
            if not value.startswith(("http://", "https://")):
                raise ValueError("api_base_url 은 http:// 또는 https:// 로 시작해야 합니다.")
            return value.rstrip("/")
        finally:
            logger.debug("MCP api_base_url 검증 완료")

    def token_list(self) -> list[str]:
        """허용 Bearer 토큰 목록을 반환합니다."""
        try:
            return [t.strip() for t in self.access_tokens.get_secret_value().split(",") if t.strip()]
        except Exception:
            logger.exception("MCP 토큰 파싱 실패")
            return []


@lru_cache
def get_mcp_settings() -> MCPSettings:
    """설정 싱글턴을 반환합니다."""
    return MCPSettings()
