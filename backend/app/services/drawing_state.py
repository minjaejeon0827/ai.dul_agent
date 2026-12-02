"""그림 놀이 진행 상태 — 상태(State) 패턴.

상태 전이:
    guessing ──맞았어──▶ correct(종료)
       │ ──아니야/힌트──▶ guessing(다음 추측, round+1)   [round < 3]
       │ ──아니야(3회째)──▶ awaiting_reveal ──정답 알려 주기──▶ revealed(종료)
       │ ──그만하기──▶ ended(종료)
    awaiting_reveal ──그만하기──▶ ended

정답 여부는 **아이의 확인**만 기준으로 하며, 단어 일치로 채점하지 않습니다.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class GameContext:
    """세션 컨텍스트(상태 객체가 다루는 데이터)."""

    session_id: str
    status: str = "guessing"
    round: int = 1
    max_rounds: int = 3
    guesses: list[dict] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)
    answer: str | None = None
    message: str = ""

    def to_dict(self) -> dict:
        """직렬화."""
        return self.__dict__.copy()

    @classmethod
    def from_dict(cls, data: dict) -> "GameContext":
        """역직렬화."""
        return cls(**data)


@dataclass(frozen=True)
class Transition:
    """상태 전이 결과: 다음 행동 지시."""

    need_guess: bool = False
    finished: bool = False


class GameState(ABC):
    """상태 인터페이스."""

    name: str = "base"

    @abstractmethod
    def on_feedback(self, ctx: GameContext, feedback: str) -> Transition: ...

    def on_reveal(self, ctx: GameContext, answer: str) -> Transition:
        """정답 공개: 어느 진행 상태에서든 아이의 답을 그대로 받아들입니다."""
        ctx.answer = answer
        ctx.status = RevealedState.name
        ctx.message = f"아하, 그랬구나! “{answer}” — 알려 줘서 고마워. 정말 멋진 이야기야."
        return Transition(finished=True)

    def on_end(self, ctx: GameContext) -> Transition:
        """그만하기."""
        ctx.status = EndedState.name
        ctx.message = "오늘 그림 놀이 즐거웠어! 다음에 또 보여 줘."
        return Transition(finished=True)


class GuessingState(GameState):
    """추측 진행 중."""

    name = "guessing"

    def on_feedback(self, ctx: GameContext, feedback: str) -> Transition:
        if feedback == "correct":
            ctx.status = CorrectState.name
            ctx.message = "와, 맞혔다! 멋진 그림을 보여 줘서 고마워."
            return Transition(finished=True)
        if ctx.round >= ctx.max_rounds:
            ctx.status = AwaitingRevealState.name
            ctx.message = "세 번 다 못 맞혔어. 무엇을 그렸는지 알려 줄래?"
            return Transition()
        ctx.round += 1
        ctx.message = "힌트 고마워! 다시 맞혀 볼게." if feedback == "hint" else "음… 다시 생각해 볼게!"
        return Transition(need_guess=True)


class AwaitingRevealState(GameState):
    """3회 모두 틀린 뒤 정답 공개를 기다리는 상태."""

    name = "awaiting_reveal"

    def on_feedback(self, ctx: GameContext, feedback: str) -> Transition:
        ctx.message = "이제 정답을 알려 줄래? '그만하기'를 눌러도 괜찮아."
        return Transition()


class _FinishedState(GameState):
    """종료 상태 공통."""

    def on_feedback(self, ctx: GameContext, feedback: str) -> Transition:
        ctx.message = "이번 놀이는 끝났어. 새 그림을 올려 줘!"
        return Transition(finished=True)

    def on_reveal(self, ctx: GameContext, answer: str) -> Transition:
        return self.on_feedback(ctx, "")

    def on_end(self, ctx: GameContext) -> Transition:
        return self.on_feedback(ctx, "")


class CorrectState(_FinishedState):
    name = "correct"


class RevealedState(_FinishedState):
    name = "revealed"


class EndedState(_FinishedState):
    name = "ended"


STATES: dict[str, GameState] = {s.name: s for s in (GuessingState(), AwaitingRevealState(), CorrectState(),
                                                    RevealedState(), EndedState())}


def state_of(ctx: GameContext) -> GameState:
    """컨텍스트의 현재 상태 객체를 반환합니다."""
    return STATES[ctx.status]
