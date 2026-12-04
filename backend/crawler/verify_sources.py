"""등록 문구 원문 대조 검증기.

목적: '실제로 존재하지 않는 문장을 만들어 내지 않는다'는 원칙을 데이터 단계에서 확인합니다.
quotes.json 의 각 문구에 대해 출처 페이지를 받아(robots·허용 호스트 준수) 원문이 실제로 있는지 대조합니다.

판정
- verified  : 원문(original_text 또는 text)이 출처 본문에 있음(유사도 ≥ 90)
- mismatch  : 페이지는 받았지만 원문을 찾지 못함 → 사람이 확인 후 수정·제외
- no_source : 출처 URL 없음(속담·고전 등) → 공신력 있는 판본을 사람이 지정
- unreachable : 네트워크·정책으로 확인 불가(샌드박스 등)

사용:
    python -m crawler.verify_sources --out reports/source_verification.json
    python -m crawler.verify_sources --fixtures tests/fixtures/crawler   # 오프라인 재현

실행이 끝나면 reports/crawler_status.json 의 verify_sources 구역에 판정 건수를 남깁니다(「연동 상태」 탭).
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import unicodedata
from pathlib import Path

from bs4 import BeautifulSoup
from rapidfuzz import fuzz

from crawler.fetchers import FetchBlocked, FetchPolicy, HttpxFetcher
from crawler.run_crawl import _relative, fixture_server, load_config
from crawler.status import now_iso, record, short_error

logger = logging.getLogger("verify_sources")
ROOT = Path(__file__).resolve().parents[1]
THRESHOLD = 90.0


def _norm(text: str) -> str:
    """비교용 정규화(따옴표·대시·공백 통일)."""
    text = unicodedata.normalize("NFKC", text)
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"').replace("—", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def match_score(needle: str, html: str) -> float:
    """본문에서 원문과 가장 비슷한 구간의 점수(0~100)."""
    try:
        body = _norm(BeautifulSoup(html, "lxml").get_text(" "))
        needle_n = _norm(needle)
        if needle_n and needle_n in body:
            return 100.0
        return float(fuzz.partial_ratio(needle_n, body)) if needle_n else 0.0
    except Exception:
        logger.exception("대조 실패")
        return 0.0


def verify(quotes: list[dict], fetcher: HttpxFetcher, url_map: dict[str, str] | None = None) -> list[dict]:
    """문구별 검증 결과 목록을 돌려줍니다."""
    cache: dict[str, str | None] = {}
    results: list[dict] = []
    try:
        for q in quotes:
            url = (url_map or {}).get(q["quote_id"]) or q.get("source_url")
            needle = q.get("original_text") or q["text"]
            row = {"quote_id": q["quote_id"], "author": q["author"], "work_title": q["work_title"], "url": url}
            if not url:
                results.append({**row, "status": "no_source", "score": None})
                continue
            if url not in cache:
                try:
                    cache[url] = fetcher.fetch(url)
                except (FetchBlocked, Exception) as exc:  # noqa: BLE001 — 네트워크 오류 포함 모두 '확인 불가'
                    logger.warning("출처 확인 불가 %s: %s", url, type(exc).__name__)
                    cache[url] = None
            html = cache[url]
            if html is None:
                results.append({**row, "status": "unreachable", "score": None})
                continue
            score = match_score(needle, html)
            results.append({**row, "status": "verified" if score >= THRESHOLD else "mismatch", "score": round(score, 1)})
        return results
    finally:
        logger.info("검증 %s건 완료", len(results))


def main(argv: list[str] | None = None) -> int:
    """CLI 진입점."""
    parser = argparse.ArgumentParser(description="등록 문구 원문 대조")
    parser.add_argument("--quotes", type=Path, default=ROOT / "data" / "quotes" / "quotes.json")
    parser.add_argument("--config", type=Path, default=ROOT / "crawler" / "sources.yaml")
    parser.add_argument("--out", type=Path, default=ROOT / "reports" / "source_verification.json")
    parser.add_argument("--fixtures", type=Path, default=None,
                        help="오프라인 재현: fixture_map.json 의 quote_id→파일 매핑으로 로컬 대조")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    fetcher: HttpxFetcher | None = None
    run: dict = {"started_at": now_iso(), "ok": False, "mode": "fixtures" if args.fixtures else "live",
                 "out": _relative(args.out), "total": 0, "summary": {}, "error": None}
    try:
        quotes = [q for q in json.loads(args.quotes.read_text(encoding="utf-8")) if q.get("servable", True)]
        config = load_config(args.config)
        if args.fixtures:
            mapping = json.loads((args.fixtures / "fixture_map.json").read_text(encoding="utf-8"))
            with fixture_server(args.fixtures.resolve()) as base:
                fetcher = HttpxFetcher(FetchPolicy(config["user_agent"], {"127.0.0.1"}, interval_seconds=0))
                url_map = {qid: f"{base}/{name}" for qid, name in mapping.items()}
                targets = [q for q in quotes if q["quote_id"] in url_map]
                results = verify(targets, fetcher, url_map)
        else:
            fetcher = HttpxFetcher(FetchPolicy(config["user_agent"], set(config["allowed_hosts"]),
                                               interval_seconds=float(config.get("request_interval_seconds", 3))))
            results = verify(quotes, fetcher)
        summary: dict[str, int] = {}
        for r in results:
            summary[r["status"]] = summary.get(r["status"], 0) + 1
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"summary": summary, "threshold": THRESHOLD, "results": results},
                                       ensure_ascii=False, indent=1), encoding="utf-8")
        logger.info("요약 %s → %s", summary, args.out)
        run.update(ok=True, total=len(results), summary=summary)
        return 0
    except Exception as exc:
        run["error"] = short_error(exc)
        logger.exception("원문 대조 실패")
        return 1
    finally:
        if fetcher:
            fetcher.close()
        record("verify_sources", {**run, "finished_at": now_iso()})


if __name__ == "__main__":
    raise SystemExit(main())
