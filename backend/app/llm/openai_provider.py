"""OpenAI gpt-6-luna 공급자(LangChain ``ChatOpenAI``).

- gpt-6-luna 는 텍스트·이미지 입력과 구조화 출력을 지원하므로 두 기능을 한 모델로 처리합니다.
- ``with_structured_output(PydanticModel)`` 로 JSON 스키마를 강제합니다.
- 타임아웃·재시도는 클라이언트 수준에서 제한해 Model DoS·비용 폭주를 막습니다.
"""

from __future__ import annotations

import base64
import json
import logging

from langchain_core.messages import HumanMessage, SystemMessage

from app.core.config import Settings
from app.llm.base import GUESS_HUMAN, GUESS_SYSTEM, GuessContext, LLMProvider, SelectionContext, select_prompt
from app.schemas.drawing import LLMGuess
from app.schemas.quotes import LLMSelection

logger = logging.getLogger(__name__)

# LLM 에 보내는 후보 필드(내부 점수·코드는 보내지 않음 — 데이터 최소화)
PUBLIC_KEYS = ("quote_id", "text", "meaning", "messages", "situations", "caution_note")


class OpenAIProvider(LLMProvider):
    """OpenAI 기반 공급자."""

    def __init__(self, settings: Settings) -> None:
        from langchain_openai import ChatOpenAI

        self.name = settings.openai_model
        self._llm = ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.openai_api_key.get_secret_value(),
            base_url=settings.openai_base_url,
            timeout=settings.openai_timeout_s,
            max_retries=2,
            reasoning_effort=settings.openai_reasoning_effort,
        )
        self._selector = select_prompt | self._llm.with_structured_output(LLMSelection, method="json_schema")
        self._guesser = self._llm.with_structured_output(LLMGuess, method="json_schema")

    async def select_quote(self, ctx: SelectionContext) -> LLMSelection:
        """후보 목록에서 문구 ID 를 고릅니다."""
        try:
            payload = {
                "summary": ctx.summary,
                "topics": ", ".join(ctx.topics) or "-",
                "modes": ", ".join(ctx.modes) or "-",
                "cautions": ", ".join(ctx.cautions) or "-",
                "candidates": json.dumps([{k: c.get(k) for k in PUBLIC_KEYS} for c in ctx.candidates],
                                         ensure_ascii=False, indent=1),
            }
            result = await self._selector.ainvoke(payload)
            return result if isinstance(result, LLMSelection) else LLMSelection.model_validate(result)
        except Exception:
            logger.exception("gpt 문구 선택 실패")
            raise

    async def guess_drawing(self, ctx: GuessContext) -> LLMGuess:
        """그림 추측(비전 입력)."""
        try:
            data_url = "data:image/png;base64," + base64.b64encode(ctx.image_png).decode()
            human = HumanMessage(content=[
                {"type": "text", "text": GUESS_HUMAN.format(
                    round=ctx.round, max_rounds=ctx.max_rounds,
                    previous=" / ".join(ctx.previous_guesses) or "없음",
                    hint=" / ".join(ctx.hints) or "없음")},
                {"type": "image_url", "image_url": {"url": data_url, "detail": "low"}},
            ])
            result = await self._guesser.ainvoke([SystemMessage(content=GUESS_SYSTEM), human])
            return result if isinstance(result, LLMGuess) else LLMGuess.model_validate(result)
        except Exception:
            logger.exception("gpt 그림 추측 실패")
            raise
