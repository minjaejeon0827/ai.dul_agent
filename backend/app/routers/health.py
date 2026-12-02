"""헬스체크 라우터(인증 없음, 민감 정보 미노출)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from app.routers.deps import get_container
from app.schemas.common import HealthResponse
from app.services.container import Container

router = APIRouter(tags=["health"])


@router.get("/healthz", response_model=HealthResponse, summary="헬스체크")
async def healthz(c: Annotated[Container, Depends(get_container)]) -> HealthResponse:
    """구성 요소 상태(저장소 종류·LLM 엔진)만 공개합니다."""
    db_ok = True
    if c.store.backend == "mysql":
        db_ok = await c.store.arun("counts") is not None
    return HealthResponse(
        status="ok" if db_ok else "degraded",
        version=c.settings.app_version,
        llm_engine=c.quotes.llm.name,
        components={"store": c.store.backend, "session_store": c.sessions.backend, "job_runner": c.jobs.name,
                    "quotes_servable": len(c.quotes.retriever.store.ids)},
    )
