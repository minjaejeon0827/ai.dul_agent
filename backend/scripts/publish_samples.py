"""예시 그림을 프런트엔드가 쓸 수 있게 static/samples 로 복사하고 manifest.json 을 만듭니다.

정답(answer_*)·힌트는 manifest 에 넣지 않습니다(아이에게 정답이 보이지 않게).
"""

from __future__ import annotations

import json
import logging
import shutil
from pathlib import Path

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("publish_samples")
ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    """복사와 매니페스트 생성을 수행합니다."""
    src, dst = ROOT / "data" / "drawings", ROOT / "static" / "samples"
    try:
        meta = json.loads((src / "drawings.json").read_text(encoding="utf-8"))
        dst.mkdir(parents=True, exist_ok=True)
        manifest = []
        for i, item in enumerate(meta, start=1):
            shutil.copy2(src / item["file"], dst / item["file"])
            manifest.append({"file": item["file"], "title": f"예시 그림 {i}"})
        (dst / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")
        logger.info("예시 그림 %s장 → %s", len(manifest), dst)
        return 0
    except Exception:
        logger.exception("예시 그림 게시 실패")
        return 1
    finally:
        logger.info("publish_samples 종료")


if __name__ == "__main__":
    raise SystemExit(main())
