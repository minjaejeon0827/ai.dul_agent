"""공공 Open API 클라이언트 기반 클래스.

디자인 패턴:
    - 템플릿 메서드(Template Method): ``fetch`` 가 [파라미터 검증 → 요청 구성 → 호출 → 형식 판별 →
      XML→JSON 변환 → 정규화] 순서를 고정하고, 각 API 는 ``build_request``·``normalize`` 만 구현합니다.
    - 어댑터(Adapter): 서로 다른 응답 형식(XML/JSON, odcloud/data.go.kr/KOSIS/커리어넷)을
      ``OpenApiResult`` 하나로 맞춥니다.
    - 프록시(Proxy): ``TTLCache`` 가 같은 요청 결과를 일정 시간 재사용해 호출 한도·지연을 줄입니다.

보안:
    - SSRF 방지: 사용자가 URL 을 넘길 수 없고, 허용 호스트 화이트리스트만 호출합니다(리다이렉트 미추종).
    - 파라미터 화이트리스트·정규식 검증(인젝션 방지), 응답 크기 제한, 타임아웃.
    - 인증키는 로그·응답에 남기지 않습니다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

import httpx

from app.core.errors import ServiceError
from app.openapi_clients.xml_json import XmlConversionError, extract_items, xml_to_json

logger = logging.getLogger(__name__)

ALLOWED_HOSTS = {"kosis.kr", "apis.data.go.kr", "api.odcloud.kr", "www.career.go.kr", "open.easylaw.go.kr"}
MAX_RESPONSE_BYTES = 5 * 1024 * 1024
SAFE_VALUE = re.compile(r"^[0-9A-Za-z가-힣ㄱ-ㅎ\s_\-.,·()]{1,60}$")


@dataclass
class OpenApiResult:
    """정규화된 결과."""

    source: str
    title: str
    items: list[dict]
    total: int | None
    raw_format: str
    license_note: str
    fetched_at: float = field(default_factory=time.time)
    cached: bool = False

    def to_dict(self) -> dict[str, Any]:
        """직렬화."""
        return self.__dict__.copy()


class TTLCache:
    """간단한 메모리 TTL 캐시(캐싱 프록시)."""

    def __init__(self, ttl_s: int = 3600, max_items: int = 256) -> None:
        self.ttl_s = ttl_s
        self.max_items = max_items
        self._data: dict[str, tuple[float, OpenApiResult]] = {}

    def get(self, key: str) -> OpenApiResult | None:
        item = self._data.get(key)
        if not item or item[0] < time.monotonic():
            self._data.pop(key, None)
            return None
        return item[1]

    def set(self, key: str, value: OpenApiResult) -> None:
        if len(self._data) >= self.max_items:
            self._data.pop(next(iter(self._data)))
        self._data[key] = (time.monotonic() + self.ttl_s, value)


class OpenApiClient(ABC):
    """Open API 클라이언트 추상 클래스.

    하위 클래스 속성:
        source: 내부 식별자.
        title: 표시 이름.
        allowed_params: 허용 파라미터와 검증 정규식.
        license_note: 이용 조건 요약(OPEN_API 검토 문서 기준).
    """

    source: str = ""
    title: str = ""
    allowed_params: dict[str, re.Pattern[str]] = {}
    license_note: str = ""

    def __init__(self, api_key: str, timeout_s: float, cache: TTLCache, operations: dict[str, str],
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.cache = cache
        self.operations = operations
        self._transport = transport  # 테스트에서 MockTransport 주입

    def validate_params(self, params: dict[str, Any]) -> dict[str, str]:
        """파라미터 화이트리스트·형식 검증."""
        clean: dict[str, str] = {}
        for key, value in params.items():
            if value in (None, ""):
                continue
            if key not in self.allowed_params:
                raise ServiceError(422, "PARAM_NOT_ALLOWED", f"허용되지 않은 파라미터: {key}")
            text = str(value).strip()
            if not self.allowed_params[key].match(text):
                raise ServiceError(422, "PARAM_INVALID", f"파라미터 형식 오류: {key}")
            clean[key] = text
        return clean

    def operation(self, name: str) -> str:
        """설정된 상세기능(operation) 경로를 반환합니다. 미설정(None)이면 503."""
        op = self.operations.get(name)
        if op is None:
            raise ServiceError(503, "OP_NOT_CONFIGURED", f"{self.title} 상세기능 경로를 설정하세요(OPENAPI_OPERATIONS.{name}).")
        if op and not re.match(r"^[A-Za-z0-9_.-]{1,80}$", op):
            raise ServiceError(500, "OP_INVALID", "operation 설정 형식 오류")
        return op

    @abstractmethod
    def build_request(self, params: dict[str, str]) -> tuple[str, dict[str, str]]:
        """(URL, 쿼리 파라미터)를 만듭니다. URL 은 반드시 허용 호스트여야 합니다."""

    def normalize(self, data: dict[str, Any]) -> tuple[list[dict], int | None]:
        """기본 정규화(data.go.kr 표준 응답)."""
        items, total, code = extract_items(data)
        if code not in (None, "00", "0", "INFO-000"):
            raise ServiceError(502, "UPSTREAM_ERROR", f"{self.title} 응답 오류 코드: {code}")
        return items, total

    async def fetch(self, params: dict[str, Any]) -> OpenApiResult:
        """템플릿 메서드: 검증 → 요청 → 파싱 → XML→JSON → 정규화.

        Raises:
            ServiceError: 키 미설정(503), 파라미터 오류(422), 상류 오류(502), 시간 초과(504).
        """
        clean = self.validate_params(params)
        cache_key = hashlib.sha256(f"{self.source}|{json.dumps(clean, sort_keys=True)}".encode()).hexdigest()
        cached = self.cache.get(cache_key)
        if cached is not None:
            return OpenApiResult(**{**cached.to_dict(), "cached": True})
        if not self.api_key:
            raise ServiceError(503, "API_KEY_MISSING", f"{self.title} 인증키가 설정되지 않았습니다.")
        url, query = self.build_request(clean)
        host = urlparse(url).hostname or ""
        if host not in ALLOWED_HOSTS or not url.startswith("https://"):
            raise ServiceError(500, "HOST_NOT_ALLOWED", "허용되지 않은 호출 대상입니다.")
        try:
            async with httpx.AsyncClient(timeout=self.timeout_s, follow_redirects=False,
                                         transport=self._transport) as client:
                response = await client.get(url, params=query, headers={"Accept": "application/json, application/xml"})
            if len(response.content) > MAX_RESPONSE_BYTES:
                raise ServiceError(502, "UPSTREAM_TOO_LARGE", "응답이 너무 큽니다.")
            if response.status_code >= 400:
                raise ServiceError(502, "UPSTREAM_HTTP", f"{self.title} HTTP {response.status_code}")
            body = response.content.lstrip()
            if body.startswith(b"<"):
                data, fmt = xml_to_json(body), "xml"  # XML TO JSON 필수 변환
            else:
                data, fmt = response.json(), "json"
            if isinstance(data, list):
                data = {"data": data}
            items, total = self.normalize(data)
            result = OpenApiResult(self.source, self.title, items, total, fmt, self.license_note)
            self.cache.set(cache_key, result)
            logger.info("Open API 호출 성공 source=%s items=%d format=%s", self.source, len(items), fmt)
            return result
        except ServiceError:
            raise
        except XmlConversionError as exc:
            raise ServiceError(502, "UPSTREAM_XML", str(exc)) from exc
        except httpx.TimeoutException as exc:
            raise ServiceError(504, "UPSTREAM_TIMEOUT", f"{self.title} 응답 시간 초과") from exc
        except Exception as exc:
            logger.exception("Open API 호출 실패 source=%s", self.source)
            raise ServiceError(502, "UPSTREAM_FAILED", f"{self.title} 호출 실패") from exc
        finally:
            logger.debug("Open API 호출 종료 source=%s", self.source)
