"""LLM 공급자 팩토리(팩토리 메서드 패턴)."""

from __future__ import annotations

import logging

from app.core.config import Settings
from app.llm.base import LLMProvider
from app.llm.offline_provider import OfflineProvider

logger = logging.getLogger(__name__)


def create_llm_provider(settings: Settings) -> LLMProvider:
    """설정에 맞는 LLM 공급자를 생성합니다.

    Args:
        settings: 설정.

    Returns:
        LLMProvider: ``openai`` 이면 gpt-6-luna, 아니면 오프라인 규칙 엔진.
    """
    provider = settings.effective_llm_provider
    try:
        if provider == "openai":
            from app.llm.openai_provider import OpenAIProvider

            logger.info("LLM 공급자: OpenAI %s", settings.openai_model)
            return OpenAIProvider(settings)
    except Exception:
        logger.exception("OpenAI 공급자 초기화 실패 — 오프라인 엔진으로 대체")
    logger.info("LLM 공급자: 오프라인 규칙 엔진")
    return OfflineProvider()
