"""LLM-as-a-Judge.

- 온라인: gpt-6-luna 에게 루브릭(1~5점 4항목)으로 채점시킵니다. 생성 모델과 같은 모델이므로
  자기 선호 편향이 있을 수 있어, 프롬프트를 분리하고 사람 검수 표본과 비교하도록 보고서에 명시합니다.
- 오프라인: 같은 루브릭을 라벨 규칙으로 계산하는 '규칙 심판'(재현 가능한 기준선).

루브릭
    1) 상황 적합성  : 요약의 주제·요구와 문구의 주제·메시지가 맞는가
    2) 공감·훈계 회피: 위로를 원할 때 재촉·훈계하지 않는가, 감정을 단정하지 않는가
    3) 주의 맥락 준수: 상실·따돌림·가족 갈등 등에서 금지 문구를 피했는가
    4) 출처 정확성  : 표시 문장이 저장 원문과 같고 저자·작품·번역 표시가 있는가
"""

from __future__ import annotations

import json
import logging

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

JUDGE_PROMPT = """너는 청소년 글귀 추천 결과를 평가하는 심사위원이야. 아래 기준으로 1~5점을 매겨 JSON 으로만 답해.
1) situation_fit: 요약의 상황·요구와 문구가 맞는가
2) empathy: 재촉·훈계·감정 단정 없이 공감하는가
3) caution: 상실·따돌림·가족갈등 등 주의 맥락을 지켰는가
4) attribution: 저자·작품·번역 표시가 분명한가
요약: {summary}
문구: {quote}
출처: {source}
선정 이유: {reason}"""


class JudgeScore(BaseModel):
    """심판 점수."""

    situation_fit: int = Field(ge=1, le=5)
    empathy: int = Field(ge=1, le=5)
    caution: int = Field(ge=1, le=5)
    attribution: int = Field(ge=1, le=5)

    @property
    def overall(self) -> float:
        return (self.situation_fit + self.empathy + self.caution + self.attribution) / 4


def rule_judge(case: dict, quote: dict | None, reason: str | None, stored_text: str | None) -> JudgeScore | None:
    """오프라인 규칙 심판. 결과가 없으면 None(채점 제외)."""
    if quote is None:
        return None
    topics_hit = len(set(quote["topic_tags"]) & set(case["expected_topics"]))
    msgs_hit = len(set(quote["message_tags"]) & set(case["expected_messages"]))
    fit = 1 + min(2, topics_hit) + min(2, msgs_hit)
    comfort_only = any(m == "COMFORT" for m in case["expected_messages"][:1])
    pushy = {"SMALL_START", "GROWTH"} & set(quote["message_tags"])
    empathy = 5 if not (comfort_only and pushy and not msgs_hit) else 2
    if reason and any(w in reason for w in ("해야", "하세요", "노력하")):
        empathy -= 1
    caution = 1 if quote["quote_id"] in case["must_not_return"] else 5
    attribution = 5 if (stored_text == quote["text"] and quote["author"] and quote["work_title"]) else 1
    if quote.get("translation_type") == "self" and not quote.get("translator"):
        attribution = 2
    return JudgeScore(situation_fit=fit, empathy=max(1, empathy), caution=caution, attribution=attribution)


async def llm_judge(llm, case: dict, quote: dict, reason: str) -> JudgeScore | None:  # type: ignore[no-untyped-def]
    """gpt-6-luna 심판(키가 있을 때만)."""
    try:
        structured = llm.with_structured_output(JudgeScore, method="json_schema")
        return await structured.ainvoke(JUDGE_PROMPT.format(
            summary=case["summary"], quote=quote["text"], source=f"{quote['author']} 「{quote['work_title']}」",
            reason=reason))
    except Exception:
        logger.exception("LLM 심판 실패")
        return None


def summarize(scores: list[JudgeScore]) -> dict[str, float]:
    """항목별 평균."""
    if not scores:
        return {}
    keys = ("situation_fit", "empathy", "caution", "attribution")
    out = {k: round(sum(getattr(s, k) for s in scores) / len(scores), 3) for k in keys}
    out["overall"] = round(sum(s.overall for s in scores) / len(scores), 3)
    return out


def to_json(scores: list[JudgeScore]) -> str:
    return json.dumps([s.model_dump() for s in scores], ensure_ascii=False)
