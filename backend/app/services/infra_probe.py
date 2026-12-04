"""Redis·Celery·크롤러 환경을 '스레드에서' 점검하는 동기 함수 모음(「연동 상태」 전용).

왜 스레드인가:
    이벤트 루프가 다른 점검(Open API 호출 준비 등)으로 잠깐 바쁘면, 비동기 PING 의 짧은 제한 시간이
    먼저 끝나 '연결 불가'로 잘못 나올 수 있습니다. Celery 워커도 동기 kombu 연결을 쓰므로,
    같은 방식(동기 + 넉넉한 제한 시간)으로 확인해야 워커가 보는 결과와 같아집니다.

보안: 접속 URL 의 비밀번호는 어디에도 내보내지 않습니다(``safe_target`` 은 호스트:포트/DB 만).
"""

from __future__ import annotations

import importlib
import logging
import os
import re
import shutil
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit

logger = logging.getLogger(__name__)

REDIS_TIMEOUT_S = 3.0
WORKER_PING_S = 1.5


@dataclass
class PingResult:
    """Redis PING 결과."""

    ok: bool
    kind: str = ""  # refused | timeout | auth | dns | url | error
    reason: str = ""
    latency_ms: float | None = None
    target: str = ""
    via_ipv4: bool = False  # localhost 로는 안 되고 127.0.0.1 로는 됨


def safe_target(url: str) -> str:
    """'호스트:포트/DB' 만 남깁니다(사용자·비밀번호 제거)."""
    try:
        parts = urlsplit(url)
        host = parts.hostname or "?"
        port = parts.port or 6379
        db = parts.path.lstrip("/") or "0"
        return f"{host}:{port}/{db}"
    except ValueError:
        return "(형식 오류)"


def _ipv4_variant(url: str) -> str | None:
    """localhost 를 127.0.0.1 로 바꾼 URL(해당 없으면 None)."""
    parts = urlsplit(url)
    if (parts.hostname or "").lower() != "localhost":
        return None
    netloc = parts.netloc.replace("localhost", "127.0.0.1").replace("LOCALHOST", "127.0.0.1")
    return urlunsplit((parts.scheme, netloc, parts.path, parts.query, parts.fragment))


def _explain(exc: BaseException) -> tuple[str, str]:
    """redis-py 예외를 (종류, 사람이 읽는 원인)으로."""
    text = str(exc)
    low = text.lower()
    name = type(exc).__name__
    if name == "AuthenticationError" or any(w in text for w in ("NOAUTH", "WRONGPASS", "invalid password", "AUTH")):
        return "auth", "비밀번호(AUTH)가 맞지 않아요."
    if name == "TimeoutError" or "timed out" in low or "timeout" in low:
        return "timeout", f"{REDIS_TIMEOUT_S:.0f}초 안에 응답이 없어요."
    if any(w in low for w in ("getaddrinfo", "name or service not known", "nodename nor servname", "11001",
                              "temporary failure in name resolution")):
        return "dns", "호스트 이름을 찾을 수 없어요."
    if "refused" in low or "거부" in low or re.search(r"\b(111|10061)\b", low):
        return "refused", "연결이 거부됐어요. Redis 가 꺼져 있거나 포트가 열려 있지 않아요."
    return "error", f"{name}: {text.splitlines()[0][:80]}" if text else name


def _ping_once(url: str) -> PingResult:
    import redis
    from redis.exceptions import RedisError

    started = time.perf_counter()
    try:
        client = redis.Redis.from_url(url, socket_connect_timeout=REDIS_TIMEOUT_S, socket_timeout=REDIS_TIMEOUT_S)
    except ValueError:
        return PingResult(False, "url", "URL 형식이 올바르지 않아요(redis://호스트:포트/번호).", target=safe_target(url))
    try:
        client.ping()
        return PingResult(True, latency_ms=round((time.perf_counter() - started) * 1000, 1), target=safe_target(url))
    except (RedisError, OSError) as exc:
        kind, reason = _explain(exc)
        return PingResult(False, kind, reason, target=safe_target(url))
    finally:
        client.close()


def redis_ping(url: str | None) -> PingResult:
    """Redis PING. localhost 로 실패하면 127.0.0.1 로 한 번 더 시도해 원인을 알려 줍니다."""
    if not url:
        return PingResult(False, "url", "URL 이 비어 있어요.")
    if not url.startswith(("redis://", "rediss://", "unix://")):
        return PingResult(False, "url", "redis:// 로 시작하는 주소가 아니에요.", target=safe_target(url))
    try:
        result = _ping_once(url)
        if not result.ok and result.kind in {"timeout", "refused"}:
            alt = _ipv4_variant(url)
            if alt:
                retry = _ping_once(alt)
                if retry.ok:
                    retry.via_ipv4 = True
                    retry.target = result.target
                    return retry
        return result
    except Exception as exc:  # noqa: BLE001 — 점검은 예외로 끝나지 않게
        logger.warning("Redis PING 점검 실패: %s", type(exc).__name__)
        return PingResult(False, "error", type(exc).__name__, target=safe_target(url))


@dataclass
class CeleryProbe:
    """Celery 브로커·워커 점검 결과."""

    broker_url_target: str
    broker: PingResult | None
    workers: list[str] = field(default_factory=list)
    worker_error: str = ""


def ping_workers(timeout: float = WORKER_PING_S) -> list[str]:
    """새 브로커 연결로 워커 PING 을 보내고 응답한 워커 이름을 돌려줍니다.

    공유 연결 풀을 쓰지 않는 이유: Redis 를 다시 켜면 FastAPI 가 들고 있던 풀의 연결이 끊긴 채 남아
    'Connection closed by server' 로 실패합니다. 점검할 때마다 새 연결을 열고 닫으면 이 문제가 없습니다.
    """
    from app.tasks.celery_app import celery_app

    with celery_app.connection_for_write() as conn:
        replies = celery_app.control.ping(timeout=timeout, connection=conn) or []
    return sorted(next(iter(r)) for r in replies if isinstance(r, dict) and r)


def celery_probe() -> CeleryProbe:
    """워커가 쓰는 것과 같은 브로커 설정(celery_app.conf.broker_url)으로 PING 하고, 워커를 부릅니다."""
    from app.tasks.celery_app import celery_app

    broker_url = str(celery_app.conf.broker_url or "")
    probe = CeleryProbe(broker_url_target=safe_target(broker_url), broker=None)
    if broker_url.startswith(("redis://", "rediss://", "unix://")):
        probe.broker = redis_ping(broker_url)
        if not probe.broker.ok:
            return probe
    try:
        probe.workers = ping_workers(WORKER_PING_S)
    except Exception as exc:  # noqa: BLE001 — 워커 PING 실패는 결과에 담아 화면에 보여 줌
        probe.worker_error = (f"{type(exc).__name__}: {str(exc).splitlines()[0][:80]}" if str(exc)
                              else type(exc).__name__)
    return probe


def worker_command() -> str:
    """이 PC 에서 워커를 켜는 명령(Windows 는 threads 풀)."""
    base = "celery -A app.tasks.celery_app.celery_app worker --loglevel=INFO"
    return f"{base} --pool=threads --concurrency=2" if sys.platform == "win32" else f"{base} --concurrency=2"


# ── 크롤러 환경 ────────────────────────────────────────────────
def _version(module: str) -> str | None:
    try:
        mod = importlib.import_module(module)
        return str(getattr(mod, "__version__", "설치됨"))
    except ImportError:
        return None


def _chrome_binary() -> str | None:
    """크롬 실행 파일 위치(없으면 None). Selenium Manager 도 같은 위치를 찾습니다."""
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        found = shutil.which(name)
        if found:
            return found
    if sys.platform == "win32":
        for base in (os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")):
            if base:
                candidate = Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"
                if candidate.is_file():
                    return str(candidate)
    if sys.platform == "darwin":
        mac = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
        if mac.is_file():
            return str(mac)
    return None


def crawler_environment() -> dict[str, Any]:
    """BeautifulSoup4·lxml·Selenium·크롬드라이버 준비 상태(브라우저는 띄우지 않음)."""
    env: dict[str, Any] = {"bs4": _version("bs4"), "lxml": _version("lxml"), "selenium": _version("selenium"),
                           "bs4_parse_ok": False, "driver": None, "chrome": None, "crawler_package": False}
    try:
        from bs4 import BeautifulSoup

        tag = BeautifulSoup("<p class='q'>ok</p>", "lxml").select_one("p.q")
        env["bs4_parse_ok"] = tag is not None and tag.get_text() == "ok"
    except Exception:  # noqa: BLE001 — lxml 미설치 등은 False 로 표시
        env["bs4_parse_ok"] = False
    driver = os.getenv("CHROMEDRIVER_PATH")
    if driver:
        env["driver"] = f"CHROMEDRIVER_PATH ({'있음' if Path(driver).is_file() else '파일 없음'})"
    else:
        try:
            from chromedriver_py import binary_path

            env["driver"] = f"chromedriver-py ({'있음' if Path(binary_path).is_file() else '파일 없음'})"
        except ImportError:
            env["driver"] = "Selenium Manager 자동 탐색"
    chrome = _chrome_binary()
    env["chrome"] = Path(chrome).name if chrome else None  # 전체 경로 대신 파일 이름만
    try:
        importlib.import_module("crawler.status")
        env["crawler_package"] = True
    except ImportError:
        env["crawler_package"] = False
    return env
