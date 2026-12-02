"""웹 입력 정제·유효성 검사 가드.

대응 취약점:
    - Stored/Reflected XSS: ``nh3`` (Rust 기반 HTML Sanitizer)로 태그를 모두 제거합니다.
    - 보이지 않는 문자·제어 문자 은닉 인젝션: LLM Guard ``InvisibleText`` 스캐너와 같은 역할.
    - 입력 오버플로·Model DoS: 길이·반복 문자 폭주 제한(AI 보안 안내서 3.4.2 입력 검증).
"""

from __future__ import annotations

import html
import re
import unicodedata

import nh3

from app.guards.base import Guard, GuardResult

_INVISIBLE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff\u00ad]")  # 이스케이프로 표기(소스에 제어문자 직접 포함 금지)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_REPEAT = re.compile(r"(.)\1{40,}")


def sanitize_text(text: str) -> str:
    """HTML 태그·제어 문자·보이지 않는 문자를 제거하고 유니코드를 정규화합니다.

    Args:
        text: 원본 입력.

    Returns:
        정제된 평문.
    """
    normalized = unicodedata.normalize("NFKC", text)
    normalized = _INVISIBLE.sub("", normalized)
    normalized = _CONTROL.sub("", normalized)
    cleaned = nh3.clean(normalized, tags=set(), attributes={}, strip_comments=True)
    cleaned = html.unescape(cleaned).replace("<", " ").replace(">", " ")
    return re.sub(r"[ \t]+", " ", cleaned).strip()


class InputValidationGuard(Guard):
    """입력 정제·길이·반복 패턴 검사."""

    name = "input_validation"

    def __init__(self, max_chars: int = 1000, min_chars: int = 2) -> None:
        super().__init__(fail_closed=True)
        self.max_chars = max_chars
        self.min_chars = min_chars

    async def _check(self, text: str) -> GuardResult:
        cleaned = sanitize_text(text)
        if len(cleaned) < self.min_chars:
            return GuardResult(self.name, "blocked", cleaned, "EMPTY_INPUT", 1.0, "정제 후 내용 없음")
        if len(cleaned) > self.max_chars:
            return GuardResult(self.name, "blocked", cleaned[: self.max_chars], "TOO_LONG", 1.0, "길이 초과")
        if _REPEAT.search(cleaned):
            return GuardResult(self.name, "blocked", cleaned, "REPEAT_FLOOD", 0.9, "같은 문자 과도 반복")
        verdict = "masked" if cleaned != text.strip() else "pass"
        return GuardResult(self.name, verdict, cleaned, "SANITIZED" if verdict == "masked" else None)
