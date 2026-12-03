"""「연동 상태」 점검 서비스.

FastAPI 가 지금 실제로 쓰고 있는 구성 요소(MySQL·Redis·Celery)와 공공 Open API 인증키를
한 번에 점검해, 사람이 읽을 수 있는 결과와 고치는 방법으로 돌려줍니다.

원칙:
    - 비밀값(키·비밀번호·접속 URL)은 결과에 넣지 않습니다. 키는 '설정됨/비어 있음'만 알려 줍니다.
    - 항목마다 시간 제한을 둬서, 하나가 멈춰도 전체 점검은 끝납니다.
    - Open API 는 캐시를 건너뛰고 소스마다 1건만 실제로 호출합니다(지금 키가 통하는지가 목적).

디자인 패턴:
    - 템플릿 메서드: ``_component`` 가 시간 제한·예외 처리를 맡고, 항목별 ``check_*`` 메서드는 판정만 합니다.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Literal

from app.core.errors import ServiceError
from app.schemas.integrations import (
    CheckStatus,
    ComponentCheck,
    IntegrationReport,
    KeyCheck,
    SourceCheck,
)

if TYPE_CHECKING:
    from app.services.container import Container

logger = logging.getLogger(__name__)

COMPONENT_TIMEOUT_S = 5.0
PROBE_CONCURRENCY = 8  # data.go.kr 초당 제한은 API(서비스)별이라 소스 여러 개를 동시에 불러도 됩니다.
WORKER_CMD = "celery -A app.tasks.celery_app.celery_app worker --loglevel=INFO --pool=solo"

# 소스별 점검용 최소 호출 파라미터(1건만 요청해 할당량을 아낍니다). 없으면 DEFAULT_PROBE.
PROBE_PARAMS: dict[str, dict[str, str]] = {
    "kosis_list": {"vwCd": "MT_ZTITLE"},
    "careernet": {"kind": "jobs"},
    "easylaw_search": {"kind": "group", "numOfRows": "1"},
    "youth1388": {"page": "1", "perPage": "1"},
    "law_search": {"query": "청소년보호법", "numOfRows": "1"},
}
DEFAULT_PROBE: dict[str, str] = {"pageNo": "1", "numOfRows": "1"}

# 화면에 보여 줄 키 이름(순서 = 화면 순서)
KEY_NAMES: dict[str, str] = {
    "DATA_GO_KR_SERVICE_KEY": "공공데이터포털 인증키",
    "KOSIS_API_KEY": "KOSIS 국가통계포털 인증키",
    "CAREERNET_API_KEY": "커리어넷 인증키",
    "EASYLAW_API_KEY": "생활법령 인증키",
}
PUBLIC_KEY_ENV = "EASYLAW_API_KEY"  # 키가 없어도 공개 호출되는 소스의 키

# 호출하지 않은 것(설정 전) — 실패로 세지 않습니다.
OFF_CODES = {"OP_NOT_CONFIGURED", "API_KEY_MISSING"}
# 실패 원인별 고치는 방법(앞에 있을수록 먼저 안내)
FIX_BY_CODE: list[tuple[str, str]] = [
    ("UPSTREAM_AUTH", ("키 값이 틀렸거나 이 API의 활용신청이 승인되지 않았어요. 키(Decoding 키 권장)를 다시 복사해 "
                       ".env 에 넣고 FastAPI를 다시 시작하세요. 승인 직후엔 반영까지 시간이 걸릴 수 있어요.")),
    ("UPSTREAM_HTTP", "HTTP 401·403이면 키나 권한 문제, 404면 주소 문제, 500번대면 기관 서버 장애예요."),
    ("UPSTREAM_TIMEOUT", "이 PC에서 기관 서버에 연결되는지 확인하세요. 회사·학교 망이면 방화벽이나 프록시가 막고 있을 수 있어요."),
    ("UPSTREAM_FAILED", "이 PC의 인터넷 연결과 방화벽·프록시 설정을 확인하세요."),
    ("UPSTREAM_ERROR", "기관 서버가 오류 코드를 돌려줬어요. 메시지의 코드를 확인하고 잠시 뒤 다시 점검하세요."),
]
AUTH_PARTIAL_FIX = ("키는 맞아요. 실패한 API는 공공데이터포털 마이페이지에서 활용신청이 승인됐는지 확인하세요. "
                    "data.go.kr 키는 API마다 따로 신청해야 해요.")
OPERATIONS_FIX = "경로 설정 전인 API는 활용신청 후 '활용명세'의 상세기능 경로를 .env 의 OPENAPI_OPERATIONS 에 넣으면 호출돼요."


ComponentId = Literal["fastapi", "database", "redis", "celery"]


@dataclass
class Verdict:
    """구성 요소 점검 판정(라우터 응답 모델로 바꾸기 전 단계)."""

    status: CheckStatus
    summary: str
    hint: str | None = None
    facts: dict[str, Any] = field(default_factory=dict)
    latency_ms: float | None = None


def _ms(started: float) -> float:
    """perf_counter 기준 경과 시간(ms, 소수 첫째 자리)."""
    return round((time.perf_counter() - started) * 1000, 1)


class IntegrationChecker:
    """컨테이너가 들고 있는 실제 연결을 점검합니다."""

    def __init__(self, container: Container) -> None:
        self.c = container
        self.settings = container.settings

    async def run(self, probe_openapi: bool = True) -> IntegrationReport:
        """전체 점검을 동시에 실행합니다.

        Args:
            probe_openapi: True 면 Open API 를 소스마다 1건씩 실제로 호출합니다.

        Returns:
            IntegrationReport.
        """
        started = time.perf_counter()
        overall: Literal["ok", "warn", "error"] = "error"
        try:
            # 빠른 점검을 먼저 끝내야 응답 시간(ms)이 Open API 호출 준비에 섞여 부풀지 않습니다.
            quick = await asyncio.gather(
                self._component("fastapi", "FastAPI 웹서버", self.check_fastapi),
                self._component("database", "MySQL 데이터베이스", self.check_database),
                self._component("redis", "Redis 세션 저장소", self.check_redis),
            )
            # Celery 워커 PING 은 1초 동안 응답을 모으므로 Open API 호출과 동시에 돌립니다.
            celery, keys = await asyncio.gather(
                self._component("celery", "Celery 작업 워커", self.check_celery),
                self.check_openapi(probe_openapi),
            )
            components = [*quick, celery]
            counts = Counter({"ok": 0, "warn": 0, "error": 0, "off": 0})
            counts.update([c.status for c in components] + [k.status for k in keys])
            overall = "error" if counts["error"] else "warn" if counts["warn"] else "ok"
            return IntegrationReport(overall=overall, checked_at=datetime.now(timezone.utc), duration_ms=_ms(started),
                                     openapi_probed=probe_openapi, counts=dict(counts), components=components,
                                     openapi=keys)
        finally:
            logger.info("연동 상태 점검 완료 overall=%s probe=%s duration_ms=%.0f", overall, probe_openapi, _ms(started))

    async def _component(self, cid: ComponentId, name: str, check: Callable[[], Awaitable[Verdict]]) -> ComponentCheck:
        """템플릿 메서드: 시간 제한·예외를 처리하고 판정을 응답 모델로 바꿉니다."""
        try:
            verdict = await asyncio.wait_for(check(), timeout=COMPONENT_TIMEOUT_S)
        except asyncio.TimeoutError:
            verdict = Verdict("error", f"{COMPONENT_TIMEOUT_S:.0f}초 안에 응답이 없어요.", "해당 서버가 멈춰 있지 않은지 확인하세요.")
        except Exception:
            logger.exception("연동 점검 실패 component=%s", cid)
            verdict = Verdict("error", "점검하다가 오류가 났어요.", "FastAPI 터미널 로그에서 '연동 점검 실패'를 찾아보세요.")
        return ComponentCheck(id=cid, name=name, status=verdict.status, summary=verdict.summary, hint=verdict.hint,
                              latency_ms=verdict.latency_ms, facts=verdict.facts)

    # ── 구성 요소 ────────────────────────────────────────────────
    async def check_fastapi(self) -> Verdict:
        """FastAPI 자체: 이 응답이 왔다는 것 자체가 연결 성공. 추천에 필요한 문장 인덱스를 함께 봅니다."""
        quotes = self.c.quotes
        servable = len(quotes.retriever.store.ids)
        facts = {"version": self.settings.app_version, "env": self.settings.env, "llm_engine": quotes.llm.name,
                 "quotes_servable": servable}
        if servable == 0:
            return Verdict("error", "응답은 하지만 추천할 수 있는 문장이 0개예요.",
                           "backend/data/quotes/quotes.json 과 backend/data/index 폴더가 있는지 확인하세요.", facts)
        return Verdict("ok", f"응답하고 있어요. 추천할 수 있는 문장 {servable}개, 추천 엔진 {quotes.llm.name}.", None, facts)

    async def check_database(self) -> Verdict:
        """MySQL: 시작할 때 고른 저장소 종류 + 지금 SELECT 1 이 되는지."""
        store, s = self.c.store, self.settings
        if store.backend == "mysql":
            facts = {"backend": "mysql", "database": s.mysql_database}
            pool = getattr(store, "pool", None)
            started = time.perf_counter()
            ok = pool is not None and await asyncio.to_thread(pool.ping)
            if ok:
                return Verdict("ok", f"MySQL '{s.mysql_database}' 데이터베이스가 응답해요.", None, facts, _ms(started))
            return Verdict("error", "FastAPI가 켜질 때는 연결됐지만 지금은 MySQL이 응답하지 않아요.",
                           "MySQL 서버(서비스)가 켜져 있는지 확인하세요.", facts, _ms(started))
        facts = {"backend": store.backend}
        if not s.use_mysql:
            return Verdict("off", "USE_MYSQL=false 라 메모리 저장소를 쓰고 있어요. FastAPI를 다시 켜면 기록이 사라져요.",
                           "MySQL을 쓰려면 .env 에서 USE_MYSQL=true 로 바꾸고 FastAPI를 다시 시작하세요.", facts)
        return Verdict("error", "FastAPI가 켜질 때 MySQL에 연결하지 못해 메모리 저장소로 실행 중이에요. "
                                "다시 켜면 기록이 사라지고 Celery도 쓸 수 없어요.",
                       "MySQL을 켜고 .env 의 MYSQL_HOST·MYSQL_PORT·MYSQL_USER·MYSQL_PASSWORD·MYSQL_DATABASE 를 "
                       "확인한 뒤 FastAPI를 다시 시작하세요.", facts)

    async def check_redis(self) -> Verdict:
        """Redis: 그림 놀이 세션 저장소가 Redis 인지, 지금 PING 이 되는지."""
        sessions, s = self.c.sessions, self.settings
        facts = {"backend": sessions.backend}
        if sessions.backend == "redis":
            started = time.perf_counter()
            if await sessions.ping():
                return Verdict("ok", "Redis가 응답해요. 그림 놀이 세션을 Redis에 잠시 보관해요.", None, facts, _ms(started))
            return Verdict("error", "FastAPI가 켜질 때는 연결됐지만 지금은 Redis가 응답하지 않아요. 그림 놀이가 실패할 수 있어요.",
                           "Redis(또는 Redis Docker 컨테이너)가 켜져 있는지 확인하세요.", facts, _ms(started))
        if not s.redis_url or s.env == "test":
            return Verdict("off", "REDIS_URL 이 비어 있어 그림 놀이 세션을 FastAPI 메모리에 보관해요.",
                           "Redis를 쓰려면 .env 에 REDIS_URL=redis://127.0.0.1:6379/0 을 넣고 FastAPI를 다시 시작하세요.", facts)
        if await self.ping_redis_url(s.redis_url):
            return Verdict("warn", "지금은 Redis가 켜져 있지만, FastAPI가 Redis보다 먼저 켜져서 세션을 메모리에 보관하고 있어요.",
                           "FastAPI만 다시 시작하면 Redis를 써요.", facts)
        return Verdict("error", "REDIS_URL 의 Redis에 연결할 수 없어 그림 놀이 세션을 메모리에 보관하고 있어요.",
                       "Redis를 켠 뒤(예: docker start redis) FastAPI를 다시 시작하세요.", facts)

    async def check_celery(self) -> Verdict:
        """Celery: 시작할 때 고른 실행기 + 지금 브로커·워커가 응답하는지."""
        s, runner = self.settings, self.c.jobs.name
        facts: dict[str, Any] = {"runner": runner}
        if s.job_runner == "background":
            return Verdict("off", "JOB_RUNNER=background 라 카드 이미지 작업을 FastAPI 안에서 처리해요.",
                           "Celery를 쓰려면 .env 에서 JOB_RUNNER=auto 로 바꾸고 워커 → FastAPI 순서로 켜세요.", facts)
        if not (s.job_runner == "celery" or s.celery_broker_url):
            return Verdict("off", "CELERY_BROKER_URL 이 비어 있어 카드 이미지 작업을 FastAPI 안에서 처리해요.",
                           "Celery를 쓰려면 .env 에 CELERY_BROKER_URL 을 넣고 워커 → FastAPI 순서로 켜세요.", facts)
        broker = s.celery_broker_url or s.redis_url or "redis://127.0.0.1:6379/0"
        if not await self.ping_redis_url(broker):
            return Verdict("error", "Celery 브로커(Redis)에 연결할 수 없어요.",
                           "Redis가 켜져 있는지, .env 의 CELERY_BROKER_URL 이 맞는지 확인하세요.", facts)
        workers = await self.celery_worker_count()
        facts["workers"] = workers
        if runner == "celery":
            if workers:
                return Verdict("ok", f"워커 {workers}개가 응답해요. 카드 이미지 작업을 워커가 처리해요.", None, facts)
            return Verdict("error", "FastAPI가 켜질 때는 워커가 있었지만 지금은 응답이 없어요. 카드 이미지 작업이 대기열에 쌓여요.",
                           f"backend 폴더에서 워커를 다시 켜세요: {WORKER_CMD}", facts)
        if self.c.store.backend != "mysql":
            return Verdict("warn", "Celery는 MySQL 저장소일 때만 써요. 지금은 MySQL이 연결되지 않아 FastAPI 안에서 처리해요.",
                           "MySQL을 먼저 연결한 뒤 FastAPI를 다시 시작하세요.", facts)
        if workers:
            return Verdict("warn", f"워커 {workers}개는 켜져 있지만, FastAPI가 워커보다 먼저 켜져서 FastAPI 안에서 처리하고 있어요.",
                           "FastAPI만 다시 시작하세요(워커 → FastAPI 순서).", facts)
        return Verdict("error", "Celery 워커가 응답하지 않아 카드 이미지 작업을 FastAPI 안에서 처리하고 있어요.",
                       f"backend 폴더에서 워커를 켠 뒤 FastAPI를 다시 시작하세요: {WORKER_CMD}", facts)

    async def ping_redis_url(self, url: str) -> bool:
        """주어진 Redis URL 에 PING(1초 제한). URL·비밀번호는 로그에 남기지 않습니다."""
        if not url.startswith(("redis://", "rediss://", "unix://")):
            return False
        import redis.asyncio as aioredis
        from redis.exceptions import RedisError

        try:
            client = aioredis.from_url(url, socket_connect_timeout=1, socket_timeout=1)
        except ValueError:
            logger.info("Redis URL 형식 오류(연동 점검)")
            return False
        try:
            return bool(await client.ping())
        except (RedisError, OSError, asyncio.TimeoutError):
            logger.info("Redis PING 실패(연동 점검)")
            return False
        finally:
            await client.aclose()

    async def celery_worker_count(self) -> int:
        """Celery 워커 PING(1초 동안 응답 수집). 블로킹 호출이라 스레드에서 실행합니다."""

        def _ping() -> int:
            from app.tasks.celery_app import celery_app

            return len(celery_app.control.ping(timeout=1.0) or [])

        return await asyncio.wait_for(asyncio.to_thread(_ping), timeout=4.0)

    # ── 공공 Open API ────────────────────────────────────────────
    def _key_configured(self, env: str) -> bool:
        secret = getattr(self.settings, env.lower(), None)
        return bool(secret and secret.get_secret_value().strip())

    async def check_openapi(self, probe: bool) -> list[KeyCheck]:
        """키별로 묶어, 키가 있는 소스만 동시에 1건씩 호출합니다."""
        registry = self.c.openapi
        groups: dict[str, list[str]] = {env: [] for env in KEY_NAMES}
        for source, env in registry.key_env.items():
            groups.setdefault(env, []).append(source)
        results: dict[str, SourceCheck] = {}
        if probe:
            gate = asyncio.Semaphore(PROBE_CONCURRENCY)

            async def _limited(source: str) -> SourceCheck:
                async with gate:
                    return await self.probe_source(source)

            targets = [src for env, srcs in groups.items()
                       if self._key_configured(env) or env == PUBLIC_KEY_ENV for src in srcs]
            for check in await asyncio.gather(*(_limited(src) for src in targets)):
                results[check.source] = check
        return [self._key_verdict(env, sources, results, probe) for env, sources in groups.items() if sources]

    async def probe_source(self, source: str) -> SourceCheck:
        """소스 하나를 캐시 없이 1건 호출합니다. 오류 메시지는 클라이언트에서 이미 키가 가려져 있습니다."""
        registry = self.c.openapi
        title = registry.clients[source].title
        params = dict(PROBE_PARAMS.get(source, DEFAULT_PROBE))
        started = time.perf_counter()
        try:
            result = await asyncio.wait_for(registry.fetch(source, params, use_cache=False),
                                            timeout=self.settings.openapi_timeout_s + 2)
            n = len(result.items)
            summary = f"응답 {n}건을 받았어요." if n else "호출은 성공했지만 받은 데이터가 0건이에요."
            return SourceCheck(source=source, title=title, status="ok", summary=summary, items=n, latency_ms=_ms(started))
        except ServiceError as exc:
            status: CheckStatus = "off" if exc.code in OFF_CODES else "error"
            # 화면이 '실패'를 따로 표시하므로 제목·'호출 실패 —' 머리말은 덜어 냅니다.
            message = exc.message.removeprefix(title).lstrip(": ").removeprefix("호출 실패 — ").strip() or exc.message
            return SourceCheck(source=source, title=title, status=status, summary=message, code=exc.code,
                               latency_ms=None if status == "off" else _ms(started))
        except asyncio.TimeoutError:
            return SourceCheck(source=source, title=title, status="error", summary="응답 시간이 초과됐어요.",
                               code="UPSTREAM_TIMEOUT", latency_ms=_ms(started))
        except Exception:
            logger.exception("연동 점검 Open API 호출 실패 source=%s", source)
            return SourceCheck(source=source, title=title, status="error", summary="호출하다가 알 수 없는 오류가 났어요.",
                               code="UPSTREAM_FAILED", latency_ms=_ms(started))

    def _key_verdict(self, env: str, sources: list[str], results: dict[str, SourceCheck], probed: bool) -> KeyCheck:
        """소스 결과를 키 하나의 판정으로 모읍니다."""
        registry = self.c.openapi
        name = KEY_NAMES.get(env, env)
        configured = self._key_configured(env)
        total = len(sources)
        if not configured and env != PUBLIC_KEY_ENV:
            skipped = [SourceCheck(source=s, title=registry.clients[s].title, status="off", summary="키가 없어 호출하지 않았어요.")
                       for s in sources]
            return KeyCheck(env=env, name=name, configured=False, status="off",
                            summary=f"키가 비어 있어요. 이 키를 쓰는 Open API {total}개를 부를 수 없어요.",
                            hint=f"backend/.env 에 {env} 값을 넣고 FastAPI를 다시 시작하세요.", sources=skipped)
        public_note = "키 없이 공개 주소로 호출해요. " if not configured else ""
        if not probed:
            return KeyCheck(env=env, name=name, configured=configured, status="ok" if configured else "off",
                            summary=public_note + "키가 설정돼 있어요. 실제 호출은 하지 않았어요." if configured
                            else public_note + "실제 호출은 하지 않았어요.")
        checks = [results[s] for s in sources if s in results]
        tally = Counter(c.status for c in checks)
        ok, err, off = tally["ok"], tally["error"], tally["off"]
        failed_codes = {c.code for c in checks if c.status == "error"}
        fix = next((text for code, text in FIX_BY_CODE if code in failed_codes), None)
        if failed_codes == {"UPSTREAM_AUTH"} and ok:
            fix = AUTH_PARTIAL_FIX
        status: CheckStatus
        if err == 0 and ok:
            status = "ok"
            summary = f"{ok}개 모두 응답해요." if not off else f"호출한 {ok}개가 모두 응답해요. {off}개는 경로 설정 전이에요."
            hint = OPERATIONS_FIX if off else None
        elif err and ok:
            status, summary, hint = "warn", f"{ok}개는 응답하고 {err}개는 실패했어요.", fix
        elif err:
            status, summary, hint = "error", f"호출한 {err}개가 모두 실패했어요.", fix
        else:
            status, summary, hint = "off", f"{off}개 모두 경로 설정 전이라 호출하지 않았어요.", OPERATIONS_FIX
        return KeyCheck(env=env, name=name, configured=configured, status=status, summary=public_note + summary,
                        hint=hint, sources=checks)
