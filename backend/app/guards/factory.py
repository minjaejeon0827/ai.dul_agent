"""가드 체인 팩토리.

디자인 패턴:
    - 추상 팩토리(Abstract Factory): 그래프 종류(quote / drawing_hint)에 맞는 가드 묶음을 생성합니다.
"""

from __future__ import annotations

from app.core.config import Settings
from app.guards.base import GuardChain
from app.guards.harm import HarmGuard
from app.guards.input_validation import InputValidationGuard
from app.guards.pii import PIIGuard
from app.guards.prompt_injection import PromptInjectionGuard
from app.guards.safeguard_client import KananaSafeguardClient


class GuardFactory:
    """설정에 따라 가드 체인을 만드는 팩토리."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        key = settings.kanana_api_key.get_secret_value()
        self._prompt_client = (
            KananaSafeguardClient(settings.kanana_prompt_guard_url, "kakaocorp/kanana-safeguard-prompt-2.1b", key)
            if settings.kanana_prompt_guard_url else None
        )
        self._harm_client = (
            KananaSafeguardClient(settings.kanana_safeguard_url, "kakaocorp/kanana-safeguard-8b", key)
            if settings.kanana_safeguard_url else None
        )
        self._pii = PIIGuard()

    @property
    def pii(self) -> PIIGuard:
        """공유 PII 가드(인식기 생성 비용을 아끼기 위해 재사용)."""
        return self._pii

    def quote_input_chain(self) -> GuardChain:
        """'오늘의 문장' 입력 체인: 정제 → 인젝션 → PII 마스킹 → 유해성/위기."""
        fail_closed = self.settings.guard_fail_closed
        return GuardChain([
            InputValidationGuard(max_chars=self.settings.max_summary_chars),
            PromptInjectionGuard(self._prompt_client, fail_closed=fail_closed),
            self._pii,
            HarmGuard(self._harm_client, fail_closed=fail_closed),
        ])

    def drawing_hint_chain(self) -> GuardChain:
        """'무슨 그림일까' 힌트·정답 텍스트 체인(짧은 입력)."""
        fail_closed = self.settings.guard_fail_closed
        return GuardChain([
            InputValidationGuard(max_chars=100, min_chars=1),
            PromptInjectionGuard(self._prompt_client, fail_closed=fail_closed),
            self._pii,
            HarmGuard(self._harm_client, fail_closed=fail_closed),
        ])
