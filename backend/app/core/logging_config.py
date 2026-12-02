"""로깅 설정 모듈.

파이썬 표준 ``logging`` 모듈만 사용합니다.

보안 요구사항 (KISA 「인공지능(AI) 보안 안내서」 3.1 로그 및 운영 데이터 보안):
    - 로그에 남는 개인정보(휴대폰 번호·이메일·주민등록번호)를 자동으로 마스킹합니다.
    - 요청마다 request_id 를 붙여 추적성을 확보합니다.

디자인 패턴:
    - 데코레이터 패턴(Decorator): ``PIIMaskingFilter`` 가 모든 로그 레코드를 감싸 마스킹합니다.
"""

from __future__ import annotations

import contextvars
import json
import logging
import logging.config
import re
from datetime import datetime, timezone
from typing import Any

# 요청 단위 추적 ID (미들웨어에서 설정)
request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")

_PII_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?<!\d)\d{6}\s*-\s*[1-8]\d{6}(?!\d)"), "<RRN>"),
    (re.compile(r"(?<!\d)01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)"), "<PHONE>"),
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z0-9.-]+"), "<EMAIL>"),
    (re.compile(r"(?<!\d)(?:\d{4}[-\s]?){3}\d{4}(?!\d)"), "<CARD>"),
    (re.compile(r"(sk-[A-Za-z0-9_\-]{8,})"), "<SECRET>"),
]


def mask_pii_text(text: str) -> str:
    """문자열 안의 개인정보·비밀키 패턴을 토큰으로 치환합니다.

    Args:
        text: 원본 문자열.

    Returns:
        마스킹된 문자열.
    """
    masked = text
    for pattern, token in _PII_PATTERNS:
        masked = pattern.sub(token, masked)
    return masked


class RequestIdFilter(logging.Filter):
    """로그 레코드에 현재 request_id 를 주입하는 필터."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401
        record.request_id = request_id_var.get()
        return True


class PIIMaskingFilter(logging.Filter):
    """로그 메시지의 개인정보를 마스킹하는 필터(데코레이터 역할)."""

    def filter(self, record: logging.LogRecord) -> bool:  # noqa: D401
        try:
            message = record.getMessage()
            record.msg = mask_pii_text(message)
            record.args = ()
        except Exception:  # 로깅 실패가 서비스 실패로 번지지 않도록 방어
            record.msg = "<log-format-error>"
            record.args = ()
        return True


class JsonFormatter(logging.Formatter):
    """한 줄 JSON 형식 포매터. Cloud Logging(GCP)에서 구조화 로그로 수집됩니다."""

    def format(self, record: logging.LogRecord) -> str:  # noqa: D401
        payload: dict[str, Any] = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "severity": record.levelname,
            "logger": record.name,
            "request_id": getattr(record, "request_id", "-"),
            "message": record.getMessage(),
        }
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else None
        return json.dumps(payload, ensure_ascii=False)


def setup_logging(level: str = "INFO", json_format: bool = True) -> None:
    """애플리케이션 전역 로깅을 설정합니다.

    Args:
        level: 로그 레벨 문자열.
        json_format: True 면 JSON 한 줄 로그, False 면 사람이 읽기 쉬운 텍스트 로그.
    """
    formatter = "json" if json_format else "plain"
    config: dict[str, Any] = {
        "version": 1,
        "disable_existing_loggers": False,
        "filters": {
            "request_id": {"()": RequestIdFilter},
            "pii": {"()": PIIMaskingFilter},
        },
        "formatters": {
            "json": {"()": JsonFormatter},
            "plain": {"format": "%(asctime)s %(levelname)s [%(request_id)s] %(name)s: %(message)s"},
        },
        "handlers": {
            "console": {
                "class": "logging.StreamHandler",
                "formatter": formatter,
                "filters": ["request_id", "pii"],
            }
        },
        "root": {"level": level, "handlers": ["console"]},
        "loggers": {
            "uvicorn.access": {"level": "WARNING"},
            "httpx": {"level": "WARNING"},
            "openai": {"level": "WARNING"},
            "presidio-analyzer": {"level": "ERROR"},
        },
    }
    try:
        logging.config.dictConfig(config)
    except Exception:  # pragma: no cover - 설정 오류 시 최소 로깅 보장
        logging.basicConfig(level=level)
        logging.getLogger(__name__).exception("로깅 설정 실패, 기본 설정으로 대체")
