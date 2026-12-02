"""'무슨 그림일까?' 서비스 — 퍼사드 + 상태 패턴.

- 업로드: 이미지 검증(image_guard) → 단서 추출 → 첫 추측(LangGraph 한 턴) → 세션 저장(TTL, 비영구)
- 피드백: 맞았어/아니야/힌트 → 상태 전이 → 필요 시 다음 추측
- 정답 공개·그만하기: 아이의 답을 그대로 수용, 세션 이미지 즉시 삭제
- 새 그림: 새 세션 → 이전 기록과 완전히 분리(초기화)
"""

from __future__ import annotations

import io
import logging
import time
import uuid
from datetime import datetime, timezone

from PIL import Image

from app.core.config import Settings
from app.core.errors import ServiceError
from app.db.store import DataStore
from app.graphs.common import EventBus
from app.graphs.drawing_graph import DrawingGraphBuilder
from app.guards.factory import GuardFactory
from app.guards.image_guard import ImageValidationError, validate_and_clean
from app.llm.base import LLMProvider
from app.llm.vision_features import DrawingFeatures, extract_features
from app.schemas.drawing import DrawingSessionResponse, GuessTurn
from app.services.drawing_state import GameContext, state_of
from app.services.session_store import SessionStore

logger = logging.getLogger(__name__)


class DrawingService:
    """그림 놀이 퍼사드."""

    def __init__(self, settings: Settings, store: DataStore, sessions: SessionStore, llm: LLMProvider,
                 guards: GuardFactory, events: EventBus) -> None:
        self.settings = settings
        self.store = store
        self.sessions = sessions
        self.llm = llm
        self.hint_chain = guards.drawing_hint_chain()
        self.graph = DrawingGraphBuilder(self.hint_chain, llm, events).build()

    @property
    def engine_info(self) -> dict[str, str]:
        """엔진 정보."""
        return {"llm": self.llm.name, "session_store": self.sessions.backend}

    async def start(self, data: bytes, request_id: str) -> DrawingSessionResponse:
        """새 그림으로 놀이를 시작합니다(이전 기록은 새 세션과 무관 — 초기화)."""
        started = time.perf_counter()
        try:
            clean = validate_and_clean(data, self.settings.drawing_max_bytes, self.settings.drawing_max_side,
                                       self.settings.drawing_llm_side)
        except ImageValidationError as exc:
            raise ServiceError(400, "INVALID_IMAGE", str(exc)) from exc
        ctx = GameContext(session_id="drw_" + uuid.uuid4().hex[:16], max_rounds=self.settings.drawing_max_guesses)
        turn = await self._turn(ctx, clean.png_bytes, request_id, new_hint=None, image=clean.image)
        ctx.message = "어디 보자… 이걸까?"
        await self.sessions.save(ctx.session_id, ctx.to_dict(), clean.png_bytes, self.settings.drawing_session_ttl_s)
        await self._save_meta(ctx)
        return self._response(ctx, started, turn.get("engine"))

    async def feedback(self, session_id: str, feedback: str, hint_text: str | None, request_id: str) -> DrawingSessionResponse:
        """맞았어/아니야/힌트 처리."""
        started = time.perf_counter()
        ctx, image = await self._load(session_id)
        if feedback == "hint" and not (hint_text or "").strip():
            raise ServiceError(422, "HINT_REQUIRED", "힌트 내용을 적어 줘.")
        transition = state_of(ctx).on_feedback(ctx, feedback)
        engine = None
        keep_message = False
        if transition.need_guess:
            turn = await self._turn(ctx, image, request_id, new_hint=hint_text if feedback == "hint" else None)
            engine = turn.get("engine")
            if turn.get("blocked_message"):
                ctx.round -= 1  # 차단된 힌트는 기회를 쓰지 않음
                ctx.message = turn["blocked_message"]
                keep_message = True
        await self._persist(ctx, transition.finished)
        return self._response(ctx, started, engine, keep_message)

    async def reveal(self, session_id: str, answer: str, request_id: str) -> DrawingSessionResponse:
        """아이가 알려 준 정답(대상·장면·상상 이야기)을 그대로 받아들입니다."""
        started = time.perf_counter()
        ctx, _ = await self._load(session_id)
        checked = await self.hint_chain.run(answer)
        if checked.blocking is not None:
            ctx.message = "그 말은 쓸 수 없어. 그림이 무엇인지 다시 알려 줄래?"
            return self._response(ctx, started, None, keep_message=True)
        transition = state_of(ctx).on_reveal(ctx, checked.text)
        await self._persist(ctx, transition.finished)
        return self._response(ctx, started, None)

    async def end(self, session_id: str) -> DrawingSessionResponse:
        """놀이를 끝내고 이미지를 즉시 삭제합니다."""
        started = time.perf_counter()
        ctx, _ = await self._load(session_id)
        transition = state_of(ctx).on_end(ctx)
        await self._persist(ctx, transition.finished)
        return self._response(ctx, started, None)

    async def delete(self, session_id: str) -> None:
        """세션·이미지 삭제(새 그림 업로드 전 초기화용)."""
        await self.sessions.delete(session_id)

    # ── 내부 ────────────────────────────────────────────────────
    async def _turn(self, ctx: GameContext, image_png: bytes, request_id: str, new_hint: str | None,
                    image: Image.Image | None = None) -> dict:
        """LangGraph 로 추측 한 턴을 실행하고 컨텍스트에 반영합니다."""
        pil = image if image is not None else Image.open(io.BytesIO(image_png)).convert("RGB")
        features: DrawingFeatures = extract_features(pil)
        state = await self.graph.ainvoke({
            "request_id": request_id, "session_id": ctx.session_id, "round": ctx.round, "max_rounds": ctx.max_rounds,
            "image_png": image_png, "features": features, "previous_guesses": [g["guess"] for g in ctx.guesses],
            "hints": list(ctx.hints), "new_hint": new_hint, "attempts": 0, "trace": [],
        })
        if not state.get("guess"):
            return {"blocked_message": state.get("message", "다시 알려 줄래?"), "engine": None}
        if new_hint:
            ctx.hints = list(state.get("hints", ctx.hints))
        ctx.guesses.append({"round": ctx.round, "guess": state["guess"], "clues": state.get("clues", [])[:3],
                            "hint_used": bool(new_hint)})
        return {"engine": state.get("engine")}

    async def _load(self, session_id: str) -> tuple[GameContext, bytes]:
        if not session_id.startswith("drw_") or len(session_id) != 20:
            raise ServiceError(400, "BAD_SESSION", "세션 형식이 올바르지 않아요.")
        state, image = await self.sessions.load(session_id)
        if state is None or image is None:
            raise ServiceError(404, "SESSION_EXPIRED", "놀이 시간이 끝났어요. 그림을 다시 올려 줘.")
        return GameContext.from_dict(state), image

    async def _persist(self, ctx: GameContext, finished: bool) -> None:
        if finished:
            await self.sessions.delete(ctx.session_id)  # 끝나면 이미지 즉시 삭제
        else:
            await self.sessions.save(ctx.session_id, ctx.to_dict(), None, self.settings.drawing_session_ttl_s)
        await self._save_meta(ctx, finished)

    async def _save_meta(self, ctx: GameContext, finished: bool = False) -> None:
        """이미지·힌트 원문 없이 진행 메타데이터만 저장합니다."""
        try:
            await self.store.arun("upsert_drawing_session", {
                "session_id": ctx.session_id, "status": ctx.status, "guesses_used": len(ctx.guesses),
                "used_hint": bool(ctx.hints), "outcome": ctx.status if finished else None,
                "ended_at": datetime.now(timezone.utc).replace(tzinfo=None) if finished else None,
            })
        except Exception:
            logger.exception("그림 세션 메타 저장 실패(놀이는 계속)")

    def _response(self, ctx: GameContext, started: float, engine: str | None,
                  keep_message: bool = False) -> DrawingSessionResponse:
        guesses = [GuessTurn(**g) for g in ctx.guesses]
        if ctx.status == "guessing" and guesses and not keep_message:
            ctx.message = guesses[-1].guess
        return DrawingSessionResponse(
            session_id=ctx.session_id, status=ctx.status, round=ctx.round, max_rounds=ctx.max_rounds,
            message=ctx.message, guesses=guesses, can_hint=ctx.status == "guessing",
            engine={**self.engine_info, "llm": engine or self.llm.name}, image_stored=False,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
