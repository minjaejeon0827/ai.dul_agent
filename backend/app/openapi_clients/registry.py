"""Open API 클라이언트 레지스트리(팩토리)."""

from __future__ import annotations

import json
import logging
import os

import httpx

from app.core.config import Settings
from app.core.errors import ServiceError
from app.openapi_clients.base import OpenApiClient, OpenApiResult, TTLCache
from app.openapi_clients.clients import (ALL_CLIENTS, CareerNetClient, EasyLawSearchClient, KosisClient,
                                         DEFAULT_OPERATIONS)

logger = logging.getLogger(__name__)


class OpenApiRegistry:
    """source 이름 → 클라이언트 인스턴스."""

    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None) -> None:
        cache = TTLCache(settings.openapi_cache_ttl_s)
        operations = dict(DEFAULT_OPERATIONS)
        try:
            operations.update(json.loads(os.environ.get("OPENAPI_OPERATIONS", "{}") or "{}"))
        except json.JSONDecodeError:
            logger.error("OPENAPI_OPERATIONS JSON 형식 오류 — 기본값 사용")
        self.clients: dict[str, OpenApiClient] = {}
        for cls in ALL_CLIENTS:
            if cls is KosisClient:
                key = settings.kosis_api_key.get_secret_value()
            elif cls is CareerNetClient:
                key = settings.careernet_api_key.get_secret_value()
            elif cls is EasyLawSearchClient:
                key = settings.easylaw_api_key.get_secret_value() or "public"
            else:
                key = settings.data_go_kr_service_key.get_secret_value()
            self.clients[cls.source] = cls(key, settings.openapi_timeout_s, cache, operations, transport)

    def list_sources(self) -> list[dict]:
        """사용 가능한 소스 목록."""
        return [{"source": c.source, "title": c.title, "params": sorted(c.allowed_params), "license": c.license_note,
                 "configured": bool(c.api_key)} for c in self.clients.values()]

    async def fetch(self, source: str, params: dict) -> OpenApiResult:
        """소스별 호출."""
        client = self.clients.get(source)
        if client is None:
            raise ServiceError(404, "UNKNOWN_SOURCE", "알 수 없는 Open API 소스입니다.")
        return await client.fetch(params)
