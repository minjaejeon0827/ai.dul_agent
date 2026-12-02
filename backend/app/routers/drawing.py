"""'무슨 그림일까?' 라우터."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, Request, UploadFile

from app.core.config import get_settings
from app.core.errors import ServiceError
from app.core.rate_limit import limiter
from app.core.security import CurrentPrincipal
from app.routers.deps import current_request_id, get_container
from app.schemas.drawing import DrawingSessionResponse, FeedbackRequest, RevealRequest
from app.services.container import Container

router = APIRouter(prefix="/api/v1/drawing", tags=["drawing"])
Dep = Annotated[Container, Depends(get_container)]
SessionId = Annotated[str, Path(pattern=r"^drw_[a-f0-9]{16}$")]
ALLOWED_CT = {"image/jpeg", "image/png", "image/jpg"}


@router.post("/sessions", response_model=DrawingSessionResponse, status_code=201, summary="그림 업로드·첫 추측")
@limiter.limit(get_settings().rate_limit_drawing)
async def start(request: Request, principal: CurrentPrincipal, c: Dep,
                image: Annotated[UploadFile, File(description="JPG 또는 PNG, 5MB 이하")]) -> DrawingSessionResponse:
    """그림을 올리면 새 세션(이전 기록 초기화)을 만들고 첫 추측을 돌려줍니다. 이미지는 영구 저장하지 않습니다."""
    if (image.content_type or "").lower() not in ALLOWED_CT:
        raise ServiceError(415, "UNSUPPORTED_TYPE", "JPG 또는 PNG 그림만 올릴 수 있어요.")
    data = await image.read(c.settings.drawing_max_bytes + 1)
    await image.close()
    return await c.drawing.start(data, current_request_id())


@router.post("/sessions/{session_id}/feedback", response_model=DrawingSessionResponse, summary="맞았어/아니야/힌트")
@limiter.limit(get_settings().rate_limit_drawing)
async def feedback(request: Request, session_id: SessionId, body: FeedbackRequest, principal: CurrentPrincipal,
                   c: Dep) -> DrawingSessionResponse:
    """아이의 피드백을 반영해 다음 추측(최대 3회) 또는 종료로 진행합니다."""
    return await c.drawing.feedback(session_id, body.feedback, body.hint_text, current_request_id())


@router.post("/sessions/{session_id}/reveal", response_model=DrawingSessionResponse, summary="정답 알려 주기")
async def reveal(session_id: SessionId, body: RevealRequest, principal: CurrentPrincipal, c: Dep) -> DrawingSessionResponse:
    """아이가 말한 대상·장면·상상 이야기를 그대로 정답으로 받아들입니다(단어 일치 채점 없음)."""
    return await c.drawing.reveal(session_id, body.answer_text, current_request_id())


@router.post("/sessions/{session_id}/end", response_model=DrawingSessionResponse, summary="그만하기")
async def end(session_id: SessionId, principal: CurrentPrincipal, c: Dep) -> DrawingSessionResponse:
    """놀이를 끝내고 이미지를 즉시 삭제합니다."""
    return await c.drawing.end(session_id)


@router.delete("/sessions/{session_id}", status_code=204, summary="세션 삭제(초기화)")
async def delete(session_id: SessionId, principal: CurrentPrincipal, c: Dep) -> None:
    """세션과 이미지를 지웁니다."""
    await c.drawing.delete(session_id)
