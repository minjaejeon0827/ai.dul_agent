"""공공 Open API 조회 라우터(에이전트·MCP 도구용).

사용자는 URL 을 넘길 수 없고 ``source`` 이름과 화이트리스트 파라미터만 넘깁니다(SSRF 차단).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request

from app.core.security import CurrentPrincipal
from app.routers.deps import get_container
from app.services.container import Container

router = APIRouter(prefix="/api/v1/openapi", tags=["openapi"])
Dep = Annotated[Container, Depends(get_container)]


@router.get("/sources", summary="연동 Open API 목록")
async def sources(principal: CurrentPrincipal, c: Dep) -> dict:
    """13개 소스의 이름·허용 파라미터·이용 조건·키 설정 여부."""
    return {"sources": c.openapi.list_sources()}


@router.get("/{source}", summary="Open API 조회(XML 응답은 JSON 으로 변환)")
async def fetch(request: Request, principal: CurrentPrincipal, c: Dep,
                source: str = Path(pattern=r"^[a-z0-9_]{3,30}$")) -> dict:
    """쿼리스트링을 소스별 화이트리스트로 검증한 뒤 호출합니다."""
    params = dict(request.query_params)
    result = await c.openapi.fetch(source, params)
    return result.to_dict()
