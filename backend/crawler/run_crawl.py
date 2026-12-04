"""문구 후보 수집 실행기(CLI).

사용 예:
    # 실제 수집(인터넷 가능 환경, robots.txt 준수, 요청 간격 3초)
    python -m crawler.run_crawl --out data/candidates --mysql

    # 오프라인 재현(테스트 고정 HTML 을 로컬 서버로 띄워 같은 파이프라인 실행)
    python -m crawler.run_crawl --fixtures tests/fixtures/crawler --out data/candidates_fixture

실행이 끝나면 reports/crawler_status.json 에 결과(건수·Selenium·BS4·MySQL 저장 여부)를 남깁니다.
React 화면 「연동 상태」 탭의 '웹크롤러' 줄이 이 기록을 읽습니다.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import yaml

from crawler.fetchers import FetchBlocked, FetchPolicy, HttpxFetcher, SeleniumFetcher
from crawler.pipeline import Candidate, CandidatePipeline, save_to_mysql, write_outputs
from crawler.status import now_iso, record, short_error

logger = logging.getLogger("crawler")
ROOT = Path(__file__).resolve().parents[1]


class _QuietHandler(http.server.SimpleHTTPRequestHandler):
    """로그를 조용히 남기는 정적 파일 핸들러."""

    def log_message(self, fmt: str, *args) -> None:  # noqa: D401
        """표준 출력 대신 logger 로 보냅니다."""
        logger.debug("fixture-server " + fmt, *args)


@contextmanager
def fixture_server(directory: Path) -> Iterator[str]:
    """고정 HTML 디렉터리를 127.0.0.1 임의 포트로 서비스합니다."""
    handler = functools.partial(_QuietHandler, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
        logger.info("fixture 서버 종료")


def load_config(path: Path) -> dict:
    """sources.yaml 을 안전하게 읽습니다(yaml.safe_load)."""
    try:
        with path.open(encoding="utf-8") as fh:
            return yaml.safe_load(fh)
    except Exception:
        logger.exception("수집 설정 읽기 실패: %s", path)
        raise


def _new_report() -> dict:
    """소스·수집기별 결과 집계 틀."""
    return {"sources": {"attempted": 0, "ok": 0, "blocked": 0, "failed": 0},
            "fetchers": {"static": {"pages": 0, "failed": 0, "error": None},
                         "selenium": {"pages": 0, "failed": 0, "error": None}}}


def crawl(config: dict, base_override: str | None = None, only: set[str] | None = None,
          report: dict | None = None) -> list[Candidate]:
    """설정의 각 소스를 수집해 후보 목록을 반환합니다.

    Args:
        report: 넘기면 소스·수집기(static=httpx+BS4, selenium=헤드리스 크롬)별 성공·실패 건수를 채웁니다.
    """
    report = report if report is not None else _new_report()
    allowed = set(config.get("allowed_hosts", []))
    interval = float(config.get("request_interval_seconds", 3.0))
    if base_override:
        allowed = {"127.0.0.1"}
        interval = 0.0
    policy = FetchPolicy(user_agent=config["user_agent"], allowed_hosts=allowed, interval_seconds=interval,
                         max_bytes=int(config.get("max_bytes", 3_000_000)))
    pipeline = CandidatePipeline()
    static = HttpxFetcher(policy)
    dynamic: SeleniumFetcher | None = None
    results: list[Candidate] = []
    try:
        for src in config["sources"]:
            if only and src["id"] not in only:
                continue
            source = dict(src)
            if base_override:
                source["url"] = f"{base_override}/{src['id']}.html"
            mode = "selenium" if source.get("mode") == "selenium" else "static"
            report["sources"]["attempted"] += 1
            try:
                if mode == "selenium":
                    dynamic = dynamic or SeleniumFetcher(policy, wait_selector=source.get("selector"))
                    html = dynamic.fetch(source["url"])
                else:
                    html = static.fetch(source["url"])
                report["fetchers"][mode]["pages"] += 1
                results.extend(pipeline.build(html, source))  # BeautifulSoup(lxml) 로 본문 문단 추출
                report["sources"]["ok"] += 1
            except FetchBlocked as exc:
                report["sources"]["blocked"] += 1
                logger.warning("수집 건너뜀(정책): %s", exc)
            except Exception as exc:
                report["sources"]["failed"] += 1
                report["fetchers"][mode]["failed"] += 1
                report["fetchers"][mode]["error"] = short_error(exc)
                logger.exception("소스 수집 실패: %s", src["id"])
        return results
    finally:
        static.close()
        if dynamic:
            dynamic.close()
        logger.info("수집 종료 — 후보 %s건", len(results))


def main(argv: list[str] | None = None) -> int:
    """CLI 진입점."""
    parser = argparse.ArgumentParser(description="오늘의 문장 후보 수집기")
    parser.add_argument("--config", type=Path, default=ROOT / "crawler" / "sources.yaml")
    parser.add_argument("--out", type=Path, default=ROOT / "data" / "candidates")
    parser.add_argument("--fixtures", type=Path, default=None, help="오프라인 고정 HTML 디렉터리")
    parser.add_argument("--only", nargs="*", default=None, help="일부 소스 ID 만 수집")
    parser.add_argument("--mysql", action="store_true", help="quote_candidates 테이블에도 저장")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    report = _new_report()
    run: dict = {"started_at": now_iso(), "ok": False, "mode": "fixtures" if args.fixtures else "live",
                 "out": _relative(args.out), "candidates": 0, "by_status": {}, "error": None,
                 "mysql": {"requested": bool(args.mysql), "saved": None, "error": None}}
    try:
        config = load_config(args.config)
        only = set(args.only) if args.only else None
        if args.fixtures:
            available = {p.stem for p in args.fixtures.glob("*.html")}
            only = (only or available) & available  # 고정본이 있는 소스만
            with fixture_server(args.fixtures.resolve()) as base:
                cands = crawl(config, base_override=base, only=only, report=report)
        else:
            cands = crawl(config, only=only, report=report)
        stats = write_outputs(cands, args.out)
        run.update(candidates=len(cands), by_status=stats)
        if args.mysql:
            try:
                run["mysql"]["saved"] = save_to_mysql(cands)
            except Exception as exc:
                run["mysql"]["error"] = short_error(exc)
                raise
        run["ok"] = True
        logger.info("결과: %s", stats)
        return 0
    except Exception as exc:
        run["error"] = run["error"] or short_error(exc)
        logger.exception("수집 실행 실패")
        return 1
    finally:
        record("run_crawl", {**run, **report, "finished_at": now_iso()})
        logger.info("run_crawl 종료")


def _relative(path: Path) -> str:
    """기록에는 backend 기준 상대 경로만 남깁니다(사용자 폴더 경로 노출 방지)."""
    try:
        return str(path.resolve().relative_to(ROOT)).replace("\\", "/")
    except ValueError:
        return path.name


if __name__ == "__main__":
    raise SystemExit(main())
