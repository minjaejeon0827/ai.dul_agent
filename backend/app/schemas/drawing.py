"""'무슨 그림일까?' 도메인 Pydantic 스키마."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

GameStatus = Literal["guessing", "awaiting_reveal", "correct", "revealed", "ended"]


class FeedbackRequest(BaseModel):
    """아이의 피드백. ``hint`` 일 때만 hint_text 가 필요합니다."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    feedback: Literal["correct", "wrong", "hint"]
    hint_text: str | None = Field(default=None, max_length=100)


class RevealRequest(BaseModel):
    """아이가 알려 주는 정답(대상·장면·상상 이야기 모두 그대로 받아들임)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    answer_text: str = Field(min_length=1, max_length=100)


class GuessTurn(BaseModel):
    """추측 한 번의 기록."""

    round: int
    guess: str
    clues: list[str] = Field(default_factory=list)
    hint_used: bool = False


class DrawingSessionResponse(BaseModel):
    """그림 놀이 세션 상태."""

    session_id: str
    status: GameStatus
    round: int
    max_rounds: int
    message: str
    guesses: list[GuessTurn]
    can_hint: bool
    engine: dict[str, str]
    image_stored: bool = False
    latency_ms: int


class LLMGuess(BaseModel):
    """비전 LLM 구조화 출력."""

    guess: str = Field(min_length=2, max_length=60, description="아이에게 건네는 짧은 추측 질문")
    clues: list[str] = Field(default_factory=list, max_length=4, description="그림에서 실제로 보이는 단서")
