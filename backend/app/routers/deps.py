"""라우터 공통 의존성."""

from __future__ import annotations

from fastapi import Request

from app.core.errors import ServiceError
from app.core.logging_config import request_id_var
from app.services.container import Container


def get_container(request: Request) -> Container:
    """lifespan 에서 만든 컨테이너를 꺼냅니다."""
    container = getattr(request.app.state, "container", None)
    if container is None:
        raise ServiceError(503, "NOT_READY", "서버가 아직 준비되지 않았어요.")
    return container


def current_request_id() -> str:
    """현재 요청 ID."""
    return request_id_var.get()
