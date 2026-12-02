"""개인정보(PII) 탐지·비식별화 가드 — Microsoft Presidio.

외부 LLM 으로 요약을 보내기 **전에** 개인정보를 마스킹합니다(AI 보안 안내서 3.4.5 데이터 최소화).

Presidio 기본 인식기는 영어 중심이므로, 한국 고유 식별정보용 커스텀 ``PatternRecognizer`` 를 등록합니다.
    - KR_RRN   : 주민등록번호(생년월일·성별 자리 형식 검증, 2020년 이후 신규 체계 호환을 위해 체크섬 미적용)
    - KR_PHONE : 휴대전화·유선 번호
    - EMAIL    : 이메일
    - CREDIT_CARD: Presidio 기본 인식기(Luhn 검증)
    - KR_SCHOOL_CLASS : 'OO중학교 2학년 3반' 같은 학교·학급(조합 시 개인 식별 위험)
    - KR_NAME_INTRO : '내 이름은 홍길동', '친구 김민지가' 같은 이름 언급 패턴
NLP 엔진(spaCy 한국어 모델)은 오프라인·경량 배포를 위해 쓰지 않고 패턴 인식기만 사용합니다.
"""

from __future__ import annotations

import logging
import re

from app.guards.base import Guard, GuardResult

logger = logging.getLogger(__name__)

try:  # Presidio 가 없으면 정규식 대체 구현으로 동작
    from presidio_analyzer import Pattern, PatternRecognizer, RecognizerResult
    from presidio_analyzer.predefined_recognizers import CreditCardRecognizer
    from presidio_anonymizer import AnonymizerEngine
    from presidio_anonymizer.entities import OperatorConfig

    PRESIDIO_AVAILABLE = True
except Exception:  # pragma: no cover
    PRESIDIO_AVAILABLE = False


ENTITY_TOKENS = {
    "KR_RRN": "<주민번호>",
    "KR_PHONE": "<전화번호>",
    "EMAIL": "<이메일>",
    "CREDIT_CARD": "<카드번호>",
    "KR_SCHOOL_CLASS": "<학교·학급>",
    "KR_NAME_INTRO": "<이름>",
}

_PATTERNS = {
    "KR_RRN": [(r"(?<!\d)\d{2}(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])\s*-\s*[1-8]\d{6}(?!\d)", 0.9)],
    "KR_PHONE": [(r"(?<!\d)01[016789][-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)", 0.85), (r"(?<!\d)0(2|[3-6][1-5])[-\s.]?\d{3,4}[-\s.]?\d{4}(?!\d)", 0.6)],
    "EMAIL": [(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+", 0.9)],
    "KR_SCHOOL_CLASS": [(r"[가-힣]{2,10}(초등학교|중학교|고등학교|초|중|고)\s*\d\s*학년\s*\d{1,2}\s*반", 0.8),
                        (r"[가-힣]{2,10}(초등학교|중학교|고등학교)", 0.5)],
    "KR_NAME_INTRO": [(r"(?<=제 이름은 )[가-힣]{2,4}", 0.7), (r"(?<=내 이름은 )[가-힣]{2,4}", 0.7),
                      (r"(?<=친구 )[김이박최정강조윤장임한오서신권황안송류홍][가-힣]{1,2}(?=(가|이|는|랑|한테|에게))", 0.6)],
}


class PIIGuard(Guard):
    """Presidio 기반 PII 마스킹 가드(차단하지 않고 마스킹 후 통과)."""

    name = "pii_presidio"

    def __init__(self) -> None:
        super().__init__(fail_closed=True)
        self._recognizers = self._build_recognizers() if PRESIDIO_AVAILABLE else []
        self._anonymizer = AnonymizerEngine() if PRESIDIO_AVAILABLE else None

    @staticmethod
    def _build_recognizers() -> list:  # type: ignore[type-arg]
        """한국형 PatternRecognizer 목록을 만듭니다."""
        recognizers = []
        for entity, patterns in _PATTERNS.items():
            recognizers.append(
                PatternRecognizer(
                    supported_entity=entity,
                    supported_language="ko",
                    patterns=[Pattern(name=f"{entity}_{i}", regex=rx, score=score) for i, (rx, score) in enumerate(patterns)],
                )
            )
        recognizers.append(CreditCardRecognizer(supported_language="ko"))
        return recognizers

    def analyze(self, text: str) -> list:  # type: ignore[type-arg]
        """PII 탐지 결과 목록을 반환합니다(겹치는 구간은 점수 높은 것 우선)."""
        results: list = []
        for recognizer in self._recognizers:
            entities = recognizer.supported_entities
            found = recognizer.analyze(text=text, entities=entities, nlp_artifacts=None)
            results.extend(r for r in found if r.score >= 0.5)
        results.sort(key=lambda r: (-r.score, r.start))
        kept: list = []
        for r in results:
            if all(r.end <= k.start or r.start >= k.end for k in kept):
                kept.append(r)
        return kept

    def mask(self, text: str) -> tuple[str, list[str]]:
        """텍스트의 PII 를 토큰으로 치환합니다.

        Returns:
            (마스킹된 텍스트, 탐지된 엔터티 종류 목록)
        """
        if not PRESIDIO_AVAILABLE or self._anonymizer is None:
            return self._regex_mask(text)
        results = self.analyze(text)
        if not results:
            return text, []
        operators = {
            entity: OperatorConfig("replace", {"new_value": token}) for entity, token in ENTITY_TOKENS.items()
        }
        anonymized = self._anonymizer.anonymize(
            text=text,
            analyzer_results=[RecognizerResult(r.entity_type, r.start, r.end, r.score) for r in results],
            operators=operators,
        )
        return anonymized.text, sorted({r.entity_type for r in results})

    @staticmethod
    def _regex_mask(text: str) -> tuple[str, list[str]]:
        """Presidio 미설치 환경용 대체 마스킹."""
        found: list[str] = []
        masked = text
        for entity, patterns in _PATTERNS.items():
            for rx, _ in patterns:
                if re.search(rx, masked):
                    found.append(entity)
                    masked = re.sub(rx, ENTITY_TOKENS[entity], masked)
        return masked, sorted(set(found))

    async def _check(self, text: str) -> GuardResult:
        masked, entities = self.mask(text)
        if entities:
            return GuardResult(self.name, "masked", masked, "PII:" + ",".join(entities), 0.5, f"{len(entities)} types")
        return GuardResult(self.name, "pass", text)
