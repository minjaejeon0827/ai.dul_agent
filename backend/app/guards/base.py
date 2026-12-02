"""가드(검증기) 공통 인터페이스와 체인.

디자인 패턴:
    - 책임 연쇄(Chain of Responsibility): ``GuardChain`` 이 가드를 순서대로 실행하고,
      어떤 가드가 차단(blocked)·위기(safety) 판정을 내리면 즉시 멈춥니다.
    - 템플릿 메서드(Template Method): ``Guard.run`` 이 공통 흐름(시간 측정·예외 처리·fail-closed)을 고정하고,
      실제 검사는 하위 클래스의 ``_check`` 가 담당합니다.

LLM Guard 의 Scanner 인터페이스(sanitized_text, is_valid, risk_score)를 참고해
``GuardResult(text, verdict, risk_score)`` 형태로 통일했습니다.
"""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Literal

logger = logging.getLogger(__name__)

Verdict = Literal["pass", "masked", "blocked", "safety"]


@dataclass
class GuardResult:
    """가드 판정 결과.

    Attributes:
        guard: 가드 이름.
        verdict: pass(통과) / masked(정제 후 통과) / blocked(차단) / safety(위기 안내 경로).
        text: 정제된 텍스트(다음 가드의 입력).
        category: 판정 분류 코드(예: PROMPT_INJECTION, S6, PII_PHONE).
        risk_score: 0~1 위험 점수.
        detail: 로그용 설명(개인정보 미포함).
    """

    guard: str
    verdict: Verdict
    text: str
    category: str | None = None
    risk_score: float = 0.0
    detail: str | None = None
    elapsed_ms: float = 0.0


@dataclass
class ChainResult:
    """체인 전체 결과."""

    text: str
    verdict: Verdict
    results: list[GuardResult] = field(default_factory=list)

    @property
    def blocking(self) -> GuardResult | None:
        """차단·위기 판정을 내린 첫 결과."""
        return next((r for r in self.results if r.verdict in ("blocked", "safety")), None)


class Guard(ABC):
    """가드 기반 클래스."""

    name: str = "guard"

    def __init__(self, fail_closed: bool = True) -> None:
        self.fail_closed = fail_closed

    async def run(self, text: str) -> GuardResult:
        """공통 실행 흐름(템플릿 메서드). 내부 오류 시 fail-closed 정책을 따릅니다."""
        start = time.perf_counter()
        try:
            result = await self._check(text)
        except Exception:
            logger.exception("가드 실행 오류 guard=%s", self.name)
            verdict: Verdict = "blocked" if self.fail_closed else "pass"
            result = GuardResult(self.name, verdict, text, "GUARD_ERROR", 1.0 if self.fail_closed else 0.0,
                                 "가드 내부 오류")
        finally:
            elapsed = (time.perf_counter() - start) * 1000
        result.elapsed_ms = round(elapsed, 2)
        return result

    @abstractmethod
    async def _check(self, text: str) -> GuardResult:
        """실제 검사 로직."""


class GuardChain:
    """가드들을 순서대로 실행하는 체인."""

    def __init__(self, guards: list[Guard]) -> None:
        self.guards = guards

    async def run(self, text: str) -> ChainResult:
        """체인을 실행합니다. 정제된 텍스트가 다음 가드로 전달됩니다.

        Args:
            text: 입력 텍스트.

        Returns:
            ChainResult.
        """
        current = text
        results: list[GuardResult] = []
        final: Verdict = "pass"
        for guard in self.guards:
            result = await guard.run(current)
            results.append(result)
            if result.verdict in ("blocked", "safety"):
                return ChainResult(current, result.verdict, results)
            if result.verdict == "masked":
                final = "masked"
            current = result.text
        return ChainResult(current, final, results)
