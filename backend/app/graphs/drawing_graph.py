"""'무슨 그림일까?' LangGraph — 추측 한 턴을 처리합니다.

    START ─ guard_hint ──(blocked)──▶ hint_rejected ─▶ END
               │  └─────(safety)──▶ hint_safety ───▶ END
               ▼
          generate_guess ─▶ validate_guess ──(위반·재시도 1회)──▶ generate_guess
                                   │ (통과 / 재시도 후 안전 문장)
                                   ▼
                                  END

게임 진행 상태(최대 3회, 정답 공개, 종료)는 ``services/drawing_state.py`` 의 상태 패턴이 관리하고,
이 그래프는 '한 번의 추측을 안전하게 만드는 일'만 담당합니다(단일 책임).
"""

from __future__ import annotations

import logging
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from app.graphs.common import EventBus, logged_node
from app.guards.base import GuardChain
from app.guards.output_guard import validate_guess
from app.llm.base import GuessContext, LLMProvider
from app.llm.offline_provider import OfflineProvider
from app.llm.vision_features import DrawingFeatures

logger = logging.getLogger(__name__)

SAFE_FALLBACK_GUESSES = (
    "어떤 이야기를 그린 걸까? 힌트를 하나 더 줄래?",
    "색이 참 다양하네! 누가 나오는 그림인지 알려 줄래?",
    "궁금해! 어디에서 있었던 일을 그린 거야?",
)


class DrawingTurnState(TypedDict, total=False):
    """한 턴 상태."""

    request_id: str
    session_id: str
    round: int
    max_rounds: int
    image_png: bytes
    features: DrawingFeatures
    previous_guesses: list[str]
    hints: list[str]
    new_hint: str | None
    route: str
    guess: str
    clues: list[str]
    attempts: int
    violations: list[str]
    engine: str
    message: str
    trace: list[dict]


class DrawingGraphBuilder:
    """그림 추측 그래프 빌더."""

    def __init__(self, hint_chain: GuardChain, llm: LLMProvider, events: EventBus) -> None:
        self.hint_chain = hint_chain
        self.llm = llm
        self.fallback = OfflineProvider()
        self.events = events

    async def guard_hint(self, state: DrawingTurnState) -> dict:
        """[검증 노드] 아이·보호자가 입력한 힌트 텍스트를 검사합니다."""
        hint = state.get("new_hint")
        if not hint:
            return {"route": "continue"}
        result = await self.hint_chain.run(hint)
        for r in result.results:
            if r.verdict != "pass":
                self.events.publish("guard", {"request_id": state["request_id"], "graph": "drawing", "guard": r.guard,
                                              "verdict": r.verdict, "category": r.category})
        blocking = result.blocking
        if blocking is not None:
            return {"route": "safety" if blocking.verdict == "safety" else "blocked"}
        return {"route": "continue", "hints": [*state.get("hints", []), result.text]}

    async def generate_guess(self, state: DrawingTurnState) -> dict:
        """비전 LLM(또는 규칙 엔진)으로 추측 문장을 만듭니다."""
        attempts = state.get("attempts", 0)
        provider = self.llm if attempts == 0 else self.fallback
        ctx = GuessContext(image_png=state["image_png"], round=state["round"], max_rounds=state["max_rounds"],
                           previous_guesses=state.get("previous_guesses", []), hints=state.get("hints", []),
                           features=state.get("features"))
        try:
            result = await provider.guess_drawing(ctx)
        except Exception:
            logger.warning("그림 추측 실패 — 규칙 엔진으로 대체")
            provider = self.fallback
            result = await self.fallback.guess_drawing(ctx)
        return {"guess": result.guess, "clues": result.clues, "attempts": attempts + 1, "engine": provider.name}

    async def validate(self, state: DrawingTurnState) -> dict:
        """[검증 노드] 심리 해석·실력 평가·반복·길이 위반을 막습니다."""
        report = validate_guess(state.get("guess", ""), state.get("previous_guesses", []))
        if report.ok:
            return {"route": "done", "guess": report.sanitized}
        self.events.publish("guard", {"request_id": state["request_id"], "graph": "drawing", "guard": "output_guess",
                                      "verdict": "blocked", "category": ",".join(report.violations)})
        if state.get("attempts", 0) < 2:
            return {"route": "retry", "violations": report.violations}
        fallback = next((g for g in SAFE_FALLBACK_GUESSES if g not in state.get("previous_guesses", [])),
                        SAFE_FALLBACK_GUESSES[0])
        return {"route": "done", "guess": fallback, "violations": report.violations}

    async def hint_rejected(self, state: DrawingTurnState) -> dict:
        """힌트 차단 시 다정한 재요청."""
        return {"message": "그 힌트는 쓸 수 없어. 그림에 대한 힌트를 다시 알려 줄래?", "guess": ""}

    async def hint_safety(self, state: DrawingTurnState) -> dict:
        """걱정되는 표현이 있으면 놀이를 멈추고 보호자 안내."""
        return {"message": "그 이야기는 꼭 믿을 수 있는 어른에게 말해 줘. 보호자 분은 1388(청소년상담전화)에서 도움을 받을 수 있어요.",
                "guess": ""}

    @staticmethod
    def _route(state: DrawingTurnState) -> str:
        return state.get("route", "continue")

    def build(self):  # type: ignore[no-untyped-def]
        """그래프를 컴파일합니다."""
        g = StateGraph(DrawingTurnState)
        g.add_node("guard_hint", logged_node("drawing.guard_hint")(self.guard_hint))
        g.add_node("generate_guess", logged_node("drawing.generate_guess")(self.generate_guess))
        g.add_node("validate_guess", logged_node("drawing.validate_guess")(self.validate))
        g.add_node("hint_rejected", logged_node("drawing.hint_rejected")(self.hint_rejected))
        g.add_node("hint_safety", logged_node("drawing.hint_safety")(self.hint_safety))
        g.add_edge(START, "guard_hint")
        g.add_conditional_edges("guard_hint", self._route,
                                {"continue": "generate_guess", "blocked": "hint_rejected", "safety": "hint_safety"})
        g.add_edge("generate_guess", "validate_guess")
        g.add_conditional_edges("validate_guess", self._route, {"retry": "generate_guess", "done": END})
        g.add_edge("hint_rejected", END)
        g.add_edge("hint_safety", END)
        return g.compile()
