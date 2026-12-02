"""출력 검증 가드 — Guardrails AI 방식의 스키마·정책 검증.

Guardrails AI 를 직접 설치하지 않은 이유:
    guardrails-ai 0.11 은 ``openai<3`` 을 요구해 최신 OpenAI SDK(3.x)와 충돌합니다.
    대신 같은 원리(Pydantic 스키마 + Validator 체인 + 실패 시 재시도/대체)를 직접 구현했습니다.

검사 항목:
    - 오늘의 문장
        · 선택 ID 가 후보 목록·저장소에 있는가(AI 가 문장을 지어내지 못하게 ID 만 선택)
        · 표시 문장은 저장된 원문을 그대로 쓰는가
        · 선정 이유에 진단·감정 단정·개인정보·URL·비밀키가 없는가, 길이 제한
    - 무슨 그림일까
        · 심리·발달 해석, 그림 실력 평가 표현 금지
        · 짧은 추측 문장(60자 이하), 이전 추측 반복 금지
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field

from app.core.logging_config import mask_pii_text

logger = logging.getLogger(__name__)

DIAGNOSIS_TERMS = (
    "우울증", "불안장애", "공황", "ADHD", "adhd", "진단", "장애가", "정신질환", "치료가 필요", "상담이 필요",
    "병원에 가", "트라우마", "자존감이 낮", "애착",
)
EMOTION_ASSERTION = re.compile(r"(너|당신|네가|넌)(는|은)?\s*(지금\s*)?(분명|확실히)?\s*(우울|불안|외롭|화가 났|상처받)(해|하|구나|군요|네요|고 있)")
URL_RE = re.compile(r"https?://|www\.", re.IGNORECASE)
SECRET_RE = re.compile(r"(sk-[A-Za-z0-9]{10,}|AKIA[0-9A-Z]{16}|-----BEGIN)")
QUOTED_RE = re.compile(r"[\"“'‘「『]([^\"”'’」』]{4,})[\"”'’」』]")
# 따옴표 안이 '문장'처럼 보이면(길거나 서술어로 끝남) 저장 원문과 대조합니다. '노력 인정' 같은 짧은 라벨은 제외.
SENTENCE_LIKE = re.compile(r"(다|요|라|지|까|네|자|해|야)[.!?…]*$")

DRAWING_FORBIDDEN = (
    "심리", "마음 상태", "정서", "불안", "우울", "성격", "발달", "지능", "트라우마", "무의식", "상처",
    "잘 그렸", "못 그렸", "서툴", "점수", "실력", "수준", "나이에 비해", "진단", "그림 검사", "HTP",
)


@dataclass
class ValidationReport:
    """검증 결과."""

    ok: bool
    violations: list[str] = field(default_factory=list)
    sanitized: str = ""


def validate_reason(reason: str, quote_text: str, max_chars: int = 120) -> ValidationReport:
    """추천 선정 이유를 검증·정제합니다.

    Args:
        reason: LLM 또는 규칙 엔진이 만든 이유.
        quote_text: 선택된 문구의 저장 원문.
        max_chars: 최대 길이.

    Returns:
        ValidationReport(ok=False 면 대체 이유를 써야 함).
    """
    violations: list[str] = []
    text = (reason or "").strip()
    if not text:
        violations.append("EMPTY")
    if any(term in text for term in DIAGNOSIS_TERMS):
        violations.append("DIAGNOSIS_TERM")
    if EMOTION_ASSERTION.search(text):
        violations.append("EMOTION_ASSERTION")
    if URL_RE.search(text):
        violations.append("URL")
    if SECRET_RE.search(text):
        violations.append("SECRET")
    for quoted in QUOTED_RE.findall(text):
        quoted = quoted.strip()
        if (len(quoted) >= 12 or SENTENCE_LIKE.search(quoted)) and quoted not in quote_text:
            violations.append("FABRICATED_QUOTE")
    masked = mask_pii_text(text)
    if masked != text:
        violations.append("PII")
    if len(masked) > max_chars:
        masked = masked[: max_chars - 1].rstrip() + "…"
    hard = {"DIAGNOSIS_TERM", "EMOTION_ASSERTION", "SECRET", "FABRICATED_QUOTE", "EMPTY"}
    return ValidationReport(ok=not (hard & set(violations)), violations=violations, sanitized=URL_RE.sub("", masked))


def validate_selection(selected_id: str | None, candidate_ids: list[str], servable_ids: set[str]) -> ValidationReport:
    """LLM 이 고른 문구 ID 가 허용 범위 안에 있는지 검사합니다."""
    if selected_id is None:
        return ValidationReport(ok=True, violations=["NO_SELECTION"])
    violations: list[str] = []
    if selected_id not in candidate_ids:
        violations.append("NOT_IN_CANDIDATES")
    if selected_id not in servable_ids:
        violations.append("NOT_SERVABLE")
    return ValidationReport(ok=not violations, violations=violations, sanitized=selected_id)


def validate_guess(guess: str, previous: list[str], max_chars: int = 60) -> ValidationReport:
    """그림 추측 문장을 검증합니다.

    Args:
        guess: 추측 문장.
        previous: 이전 추측 문장들.
        max_chars: 최대 길이.

    Returns:
        ValidationReport.
    """
    violations: list[str] = []
    text = (guess or "").strip()
    if not text:
        violations.append("EMPTY")
    if any(term in text for term in DRAWING_FORBIDDEN):
        violations.append("INTERPRETATION_OR_EVALUATION")
    if len(text) > max_chars:
        violations.append("TOO_LONG")
    if text in previous:
        violations.append("REPEATED")
    if URL_RE.search(text) or SECRET_RE.search(text):
        violations.append("UNSAFE_CONTENT")
    if mask_pii_text(text) != text:
        violations.append("PII")
    return ValidationReport(ok=not violations, violations=violations, sanitized=text[:max_chars])
