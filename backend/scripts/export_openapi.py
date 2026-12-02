"""OpenAPI(JSON) 명세를 docs/api/openapi.json 으로 내보냅니다(운영에서는 /docs 가 꺼져 있으므로 문서로 배포)."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

os.environ.setdefault("ENV", "development")
logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("export_openapi")
ROOT = Path(__file__).resolve().parents[2]
import sys  # noqa: E402

sys.path.insert(0, str(ROOT / "backend"))  # scripts/ 에서 직접 실행해도 app 패키지를 찾도록


def main() -> int:
    """앱을 만들고 스키마를 저장합니다(DB·LLM 연결 없이 라우트 정의만 읽음)."""
    try:
        from app.core.config import Settings
        from app.main import create_app

        app = create_app(Settings(env="development", use_mysql=False, redis_url=None, llm_provider="offline"))
        out = ROOT / "docs" / "api" / "openapi.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(app.openapi(), ensure_ascii=False, indent=1), encoding="utf-8")
        logger.info("OpenAPI 저장 → %s (경로 %s개)", out, len(app.openapi()["paths"]))
        return 0
    except Exception:
        logger.exception("OpenAPI 내보내기 실패")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
