"""비동기 작업 라우터 — 202 접수 → 상태 조회 → 결과 다운로드."""

from __future__ import annotations

from pathlib import Path as FsPath
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, Path
from fastapi.responses import FileResponse

from app.core.errors import ServiceError
from app.core.security import CurrentPrincipal
from app.routers.deps import get_container
from app.schemas.common import CardJobRequest, EvalJobRequest, JobCreateResponse, JobStatusResponse
from app.services.container import Container

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])
Dep = Annotated[Container, Depends(get_container)]
JobId = Annotated[str, Path(pattern=r"^job_[a-f0-9]{16}$")]


def _created(job_id: str, message: str) -> JobCreateResponse:
    return JobCreateResponse(job_id=job_id, status="queued", message=message, status_url=f"/api/v1/jobs/{job_id}")


@router.post("/card", response_model=JobCreateResponse, status_code=202, summary="카드 이미지 생성 작업")
async def create_card(body: CardJobRequest, principal: CurrentPrincipal, c: Dep, bg: BackgroundTasks) -> JobCreateResponse:
    """카드 PNG 렌더링을 작업 큐에 넣습니다."""
    job_id = c.jobs.submit("render_card", body.model_dump(), principal.subject, bg)
    return _created(job_id, "카드 이미지를 만드는 중이에요. 잠시 후 내려받을 수 있어요.")


@router.post("/evaluation", response_model=JobCreateResponse, status_code=202, summary="평가 실행 작업")
async def create_eval(body: EvalJobRequest, principal: CurrentPrincipal, c: Dep, bg: BackgroundTasks) -> JobCreateResponse:
    """골든셋 평가를 작업 큐에서 실행합니다(서비스 계정 권장)."""
    job_id = c.jobs.submit("evaluation", body.model_dump(), principal.subject, bg)
    return _created(job_id, "평가를 실행하는 중이에요.")


@router.get("/{job_id}", response_model=JobStatusResponse, summary="작업 상태")
async def status(job_id: JobId, principal: CurrentPrincipal, c: Dep) -> JobStatusResponse:
    """작업 진행률·결과 다운로드 주소."""
    job = await c.store.arun("get_job", job_id)
    if not job or job.get("created_by") not in (principal.subject, None):
        raise ServiceError(404, "NOT_FOUND", "작업을 찾을 수 없어요.")
    return JobStatusResponse(job_id=job_id, job_type=job["job_type"], status=job["status"], progress=job.get("progress", 0),
                             download_url=f"/api/v1/jobs/{job_id}/download" if job["status"] == "done" else None,
                             error=job.get("error"))


@router.get("/{job_id}/download", summary="작업 결과 다운로드")
async def download(job_id: JobId, principal: CurrentPrincipal, c: Dep) -> FileResponse:
    """완료된 작업 결과 파일. 경로는 서버가 만든 값만 사용(경로 조작 방지)."""
    job = await c.store.arun("get_job", job_id)
    if not job or job["status"] != "done" or job.get("created_by") != principal.subject:
        raise ServiceError(404, "NOT_FOUND", "결과 파일이 없어요.")
    path = FsPath(job["result_path"]).resolve()
    base = (c.settings.reports_dir / "jobs").resolve()
    if base not in path.parents or not path.is_file():
        raise ServiceError(404, "NOT_FOUND", "결과 파일이 없어요.")
    media = "image/png" if path.suffix == ".png" else "application/json"
    return FileResponse(path, media_type=media, filename=path.name)
