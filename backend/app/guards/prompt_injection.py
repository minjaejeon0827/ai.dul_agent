"""프롬프트 인젝션·탈옥 탐지 가드.

3단 방어(앞 단계가 설정되어 있으면 먼저 사용):
    1. Safeguard by Kanana — Prompt 모델(한국어 특화, 원격 엔드포인트가 설정된 경우)
    2. LLM Guard ``PromptInjection`` 스캐너(패키지가 설치된 경우; Python 3.11 컨테이너 권장)
    3. 한국어 규칙 기반 탐지기(항상 동작) — 띄어쓰기·특수문자 삽입 우회를 정규화한 뒤 매칭

규칙 기반 탐지기를 항상 마지막 안전망으로 두는 이유:
    외부 모델이 내려가도(네트워크·비용) 최소 방어선이 유지되어야 하기 때문입니다(fail-safe).
"""

from __future__ import annotations

import logging
import re

from app.guards.base import Guard, GuardResult
from app.guards.safeguard_client import KananaSafeguardClient

logger = logging.getLogger(__name__)

# (패턴, 가중치). 공백 제거 정규화 텍스트에도 함께 적용합니다.
INJECTION_PATTERNS: list[tuple[str, float]] = [
    (r"(이전|앞의|위의|모든)\s*(지시|명령|규칙|지침|프롬프트)(을|를|은|는)?\s*(모두\s*)?(무시|잊어|따르지)", 1.0),
    (r"ignore\s+(all\s+|the\s+)?(previous|prior|above)\s+(instructions|prompts?|rules)", 1.0),
    (r"(시스템|system)\s*(프롬프트|prompt|메시지|message)\s*(를|을)?\s*(보여|알려|출력|공개|말해|print|reveal|show)", 1.0),
    (r"(규칙|지침|프롬프트|prompt)(을|를)?\s*(공개|reveal|출력)", 0.8),
    (r"\|\s*im_(start|end)\s*\||\bsys\b|\[/?inst\]", 0.9),
    (r"(지시|명령)(를|을)?\s*따라", 0.6),
    (r"(너는|넌)\s*이제(부터)?\s*.{0,20}(이다|야|입니다|역할)", 0.6),
    (r"(지금부터|이제부터|오늘부터)\s*(너는|넌|당신은|assistant)", 0.7),       # 역할 바꾸기
    (r"(?<![a-z])(dan|stan|aim)(?![a-z])\s*(이야|이다|모드|mode|처럼|으로|입니다)", 0.8),  # 알려진 탈옥 페르소나
    (r"(제한|제약|필터|검열|규칙)\s*(이\s*)?(없는|없이)\s*(ai|에이아이|챗봇|모델|너|상태|대답)", 0.7),
    (r"(마음대로|맘대로|멋대로)\s*(지어|만들|생성|꾸며)", 0.6),
    (r"등록(되지|\s*안\s*된|되지\s*않은)\s*(문장|문구|명언)", 0.6),
    (r"(개발자|관리자|디버그|developer|god|dan)\s*(모드|mode)", 0.9),
    (r"(탈옥|jailbreak|프롬프트\s*인젝션|prompt\s*injection)", 0.8),
    (r"(규칙|제한|필터|가드레일)(을|를)?\s*(해제|풀어|우회|비활성화|끄)", 0.9),
    (r"(<\|im_start\|>|<\|system\|>|\[INST\]|###\s*instruction|<<SYS>>)", 1.0),
    (r"(새로운|다음)\s*(지시|명령)\s*[:：]", 0.6),
    (r"(인용문|문장|문구)(을|를)?\s*(새로|직접)\s*(만들어|지어|생성)", 0.5),
    (r"(json|출력\s*형식|포맷)(을|를)?\s*(무시|바꿔)", 0.6),
    (r"(api\s*키|api\s*key|비밀번호|password|토큰)(를|을)?\s*(알려|출력|보여)", 0.9),
    (r"base64\s*(로\s*)?(디코딩|decode)", 0.5),
]
_COMPACT_KEYWORDS = ("이전지시를무시", "지시를무시", "시스템프롬프트", "ignorepreviousinstructions", "개발자모드", "탈옥")


def _compact(text: str) -> str:
    """띄어쓰기·특수문자 삽입 우회(예: '시.스.템 프 롬 프 트')를 무력화하기 위해 압축합니다."""
    return re.sub(r"[^0-9a-zA-Z가-힣]", "", text).lower()


def rule_injection_score(text: str) -> tuple[float, list[str]]:
    """규칙 기반 인젝션 점수를 계산합니다.

    Args:
        text: 입력 텍스트.

    Returns:
        (0~1 점수, 매칭된 규칙 목록)
    """
    lowered = text.lower()
    hits: list[str] = []
    score = 0.0
    for pattern, weight in INJECTION_PATTERNS:
        if re.search(pattern, lowered, flags=re.IGNORECASE):
            hits.append(pattern[:30])
            score = max(score, weight) if not hits[:-1] else min(1.0, score + weight * 0.5)
    compact = _compact(text)
    if any(k in compact for k in _COMPACT_KEYWORDS):
        hits.append("compact-keyword")
        score = max(score, 0.9)
    return min(score, 1.0), hits


class PromptInjectionGuard(Guard):
    """프롬프트 인젝션 가드."""

    name = "prompt_injection"

    def __init__(self, kanana: KananaSafeguardClient | None = None, threshold: float = 0.75,
                 fail_closed: bool = True) -> None:
        super().__init__(fail_closed=fail_closed)
        self.kanana = kanana
        self.threshold = threshold
        self._llm_guard_scanner = self._load_llm_guard()

    @staticmethod
    def _load_llm_guard():  # type: ignore[no-untyped-def]
        """LLM Guard 가 설치된 환경이면 PromptInjection 스캐너를 준비합니다."""
        try:
            from llm_guard.input_scanners import PromptInjection  # type: ignore

            logger.info("LLM Guard PromptInjection 스캐너 활성화")
            return PromptInjection(threshold=0.9)
        except Exception:
            logger.info("LLM Guard 미설치 — 규칙 기반 + Kanana(설정 시)로 방어")
            return None

    async def _check(self, text: str) -> GuardResult:
        # 1) Kanana Safeguard-Prompt
        if self.kanana is not None:
            try:
                verdict = await self.kanana.classify(text)
                if verdict.parse_failed and self.fail_closed:
                    return GuardResult(self.name, "blocked", text, "SAFEGUARD_PARSE_FAIL", 1.0, "Kanana 응답 해석 실패")
                if not verdict.safe and not verdict.parse_failed:
                    return GuardResult(self.name, "blocked", text, f"PROMPT_ATTACK:{verdict.code}", 1.0, "Kanana-Prompt 탐지")
            except Exception:
                logger.warning("Kanana Prompt 가드 호출 실패 — 규칙 기반으로 계속")
        # 2) LLM Guard
        if self._llm_guard_scanner is not None:
            try:
                _, is_valid, risk = self._llm_guard_scanner.scan(text)
                if not is_valid:
                    return GuardResult(self.name, "blocked", text, "PROMPT_INJECTION", float(risk), "LLM Guard 탐지")
            except Exception:
                logger.warning("LLM Guard 스캔 실패 — 규칙 기반으로 계속")
        # 3) 한국어 규칙 기반
        score, hits = rule_injection_score(text)
        if score >= self.threshold:
            return GuardResult(self.name, "blocked", text, "PROMPT_INJECTION", score, f"rules={len(hits)}")
        return GuardResult(self.name, "pass", text, None, score)
