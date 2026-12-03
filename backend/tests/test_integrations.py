"""「연동 상태」 점검: 권한, 판정 규칙, Open API 실제 호출(캐시 우회), 비밀값 미노출, 속도 제한."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from app.core.security import Principal, can_check_integrations
from app.openapi_clients.registry import OpenApiRegistry
from app.services.integration_check import AUTH_PARTIAL_FIX, IntegrationChecker
from tests.conftest import make_settings

DATA_KEY = "secret-data-go-kr-key-123"


def _clean(**overrides):
    """CELERY·REDIS·Open API 값이 로컬 .env 에서 섞여 들어오지 않게 비워 둔 테스트 설정."""
    base = {"celery_broker_url": None, "celery_result_backend": None, "job_runner": "auto",
            "data_go_kr_service_key": "", "kosis_api_key": "", "careernet_api_key": "", "easylaw_api_key": "",
            "openapi_timeout_s": 2.0}
    base.update(overrides)
    return make_settings(**base)


def _fake_container(settings, *, store_backend="memory", session_backend="memory", runner="background",
                    session_ping=True, registry=None):
    """IntegrationChecker 가 읽는 속성만 가진 가짜 컨테이너."""

    async def _ping() -> bool:
        return session_ping

    return SimpleNamespace(
        settings=settings,
        quotes=SimpleNamespace(retriever=SimpleNamespace(store=SimpleNamespace(ids=["Q001", "Q002"])),
                               llm=SimpleNamespace(name="offline-rules")),
        store=SimpleNamespace(backend=store_backend, pool=SimpleNamespace(ping=lambda: True)),
        sessions=SimpleNamespace(backend=session_backend, ping=_ping),
        jobs=SimpleNamespace(name=runner),
        openapi=registry or OpenApiRegistry(settings),
    )


# ── 권한 ─────────────────────────────────────────────────────────
def test_status_requires_credentials(client):
    assert client.get("/api/v1/integrations/status?probe_openapi=false").status_code == 401


def test_production_allows_only_service_key_and_ops_usernames():
    prod = make_settings(env="production", mysql_password="pw", ops_usernames="ops-kim, ops-lee")
    assert can_check_integrations(Principal("service-client", "service"), prod)
    assert can_check_integrations(Principal("ops-lee", "user"), prod)
    assert not can_check_integrations(Principal("demo", "user"), prod)
    assert can_check_integrations(Principal("demo", "user"), make_settings())  # 개발·테스트는 로그인만 하면 허용


def test_me_tells_the_frontend_whether_to_show_the_tab(client):
    token = client.post("/api/v1/auth/token", data={"username": "demo", "password": "demo-pass-1234"}).json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).json()
    assert me["can_check_integrations"] is True


# ── 엔드포인트 ───────────────────────────────────────────────────
def test_status_reports_every_component_without_calling_open_api(client, api_headers):
    res = client.get("/api/v1/integrations/status?probe_openapi=false", headers=api_headers)
    assert res.status_code == 200
    body = res.json()
    assert [c["id"] for c in body["components"]] == ["fastapi", "database", "redis", "celery"]
    fastapi = body["components"][0]
    assert fastapi["status"] == "ok" and fastapi["facts"]["quotes_servable"] >= 60
    assert [k["env"] for k in body["openapi"]] == ["DATA_GO_KR_SERVICE_KEY", "KOSIS_API_KEY", "CAREERNET_API_KEY",
                                                  "EASYLAW_API_KEY"]
    assert body["openapi_probed"] is False
    assert sum(body["counts"].values()) == 8
    assert body["overall"] in {"ok", "warn", "error"}
    assert "no-store" in res.headers.get("cache-control", "")


def test_status_rate_limit(client, api_headers):
    codes = [client.get("/api/v1/integrations/status?probe_openapi=false", headers=api_headers).status_code
             for _ in range(8)]
    assert codes[:6] == [200] * 6 and 429 in codes


# ── 구성 요소 판정 ───────────────────────────────────────────────
def test_memory_store_with_mysql_wanted_is_an_error_with_a_fix():
    checker = IntegrationChecker(_fake_container(_clean(use_mysql=True)))
    verdict = asyncio.run(checker.check_database())
    assert verdict.status == "error" and "MYSQL_HOST" in (verdict.hint or "")


def test_redis_started_after_fastapi_is_a_warning(monkeypatch):
    checker = IntegrationChecker(_fake_container(_clean(redis_url="redis://127.0.0.1:6399/0", env="development")))

    async def _alive(url: str) -> bool:
        return True

    monkeypatch.setattr(checker, "ping_redis_url", _alive)
    verdict = asyncio.run(checker.check_redis())
    assert verdict.status == "warn" and "다시 시작" in (verdict.hint or "")


def test_redis_in_use_but_not_answering_is_an_error():
    checker = IntegrationChecker(_fake_container(_clean(), session_backend="redis", session_ping=False))
    assert asyncio.run(checker.check_redis()).status == "error"


@pytest.mark.parametrize(
    ("runner", "store", "workers", "expected", "phrase"),
    [
        ("celery", "mysql", 2, "ok", "워커 2개"),
        ("celery", "mysql", 0, "error", "--pool=solo"),
        ("background", "mysql", 1, "warn", "FastAPI만 다시 시작"),
        ("background", "memory", 1, "warn", "MySQL"),
        ("background", "mysql", 0, "error", "--pool=solo"),
    ],
)
def test_celery_verdicts(monkeypatch, runner, store, workers, expected, phrase):
    settings = _clean(celery_broker_url="redis://127.0.0.1:6399/1")
    checker = IntegrationChecker(_fake_container(settings, store_backend=store, runner=runner))

    async def _alive(url: str) -> bool:
        return True

    async def _workers() -> int:
        return workers

    monkeypatch.setattr(checker, "ping_redis_url", _alive)
    monkeypatch.setattr(checker, "celery_worker_count", _workers)
    verdict = asyncio.run(checker.check_celery())
    assert verdict.status == expected
    assert phrase in f"{verdict.summary} {verdict.hint}"


def test_celery_without_broker_setting_is_off_not_error():
    checker = IntegrationChecker(_fake_container(_clean()))
    verdict = asyncio.run(checker.check_celery())
    assert verdict.status == "off" and "CELERY_BROKER_URL" in verdict.summary


def test_celery_broker_down_is_an_error(monkeypatch):
    checker = IntegrationChecker(_fake_container(_clean(celery_broker_url="redis://127.0.0.1:6399/1")))

    async def _dead(url: str) -> bool:
        return False

    monkeypatch.setattr(checker, "ping_redis_url", _dead)
    assert asyncio.run(checker.check_celery()).status == "error"


# ── Open API 실제 호출 ───────────────────────────────────────────
GATEWAY_30 = (b"<OpenAPI_ServiceResponse><cmmMsgHeader><errMsg>SERVICE ERROR</errMsg>"
              b"<returnAuthMsg>SERVICE_KEY_IS_NOT_REGISTERED_ERROR</returnAuthMsg><returnReasonCode>30</returnReasonCode>"
              b"</cmmMsgHeader></OpenAPI_ServiceResponse>")


def _transport(calls: list[str]) -> httpx.MockTransport:
    """youth_center 는 성공, youth_mental 은 활용신청 안 됨(30), 나머지 data.go.kr 은 성공, easylaw 는 성공."""

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        if "getYouthCnslCohortSttsMtlService" in request.url.path:
            return httpx.Response(200, content=GATEWAY_30)
        if "easylaw" in request.url.host:
            assert "apiKey" not in parse_qs(urlparse(str(request.url)).query)  # 키 없으면 공개 호출
            return httpx.Response(200, json={"data": [{"groupNm": "가족"}]})
        if "odcloud" in request.url.host:
            return httpx.Response(200, json={"data": [{"구분": "1"}], "totalCount": 1})
        body = {"response": {"header": {"resultCode": "00", "resultMsg": "OK"},
                             "body": {"items": {"item": [{"name": "센터"}]}, "totalCount": 1}}}
        return httpx.Response(200, json=body)

    return httpx.MockTransport(handler)


def test_probe_groups_results_by_key_and_explains_partial_auth_failures():
    calls: list[str] = []
    settings = _clean(data_go_kr_service_key=DATA_KEY)
    registry = OpenApiRegistry(settings, transport=_transport(calls))
    report = asyncio.run(IntegrationChecker(_fake_container(settings, registry=registry)).run(probe_openapi=True))
    keys = {k.env: k for k in report.openapi}

    data = keys["DATA_GO_KR_SERVICE_KEY"]
    by_source = {s.source: s for s in data.sources}
    assert data.configured and data.status == "warn"
    assert by_source["youth_center"].status == "ok" and by_source["youth_center"].items == 1
    assert by_source["youth_mental"].status == "error" and by_source["youth_mental"].code == "UPSTREAM_AUTH"
    assert by_source["youth_mental"].summary.startswith("SERVICE_KEY_IS_NOT_REGISTERED_ERROR(30)")
    assert by_source["kcps_survey"].status == "off" and by_source["kcps_survey"].code == "OP_NOT_CONFIGURED"
    assert data.hint is not None and data.hint.startswith(AUTH_PARTIAL_FIX)

    assert keys["KOSIS_API_KEY"].status == "off" and not keys["KOSIS_API_KEY"].configured
    assert all(s.status == "off" for s in keys["CAREERNET_API_KEY"].sources)
    easylaw = keys["EASYLAW_API_KEY"]
    assert easylaw.status == "ok" and "공개 주소" in easylaw.summary
    assert report.overall == "warn"
    assert not any("kosis" in path for path in calls)  # 키가 없는 소스는 부르지 않음
    assert DATA_KEY not in report.model_dump_json()  # 비밀값 미노출


def test_probe_bypasses_the_cache_so_a_fixed_key_shows_up_immediately():
    calls: list[str] = []
    settings = _clean(data_go_kr_service_key=DATA_KEY)
    registry = OpenApiRegistry(settings, transport=_transport(calls))
    checker = IntegrationChecker(_fake_container(settings, registry=registry))
    asyncio.run(checker.probe_source("youth_center"))
    asyncio.run(checker.probe_source("youth_center"))
    assert sum("teenDscsnSrcnServiceV2" in p for p in calls) == 2
    asyncio.run(registry.fetch("youth_center", {"pageNo": "1", "numOfRows": "1"}))  # 일반 호출은 캐시 사용
    assert sum("teenDscsnSrcnServiceV2" in p for p in calls) == 2


def test_unreachable_open_api_is_reported_per_source():
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("blocked", request=request)

    settings = _clean(kosis_api_key="kosis-secret")
    registry = OpenApiRegistry(settings, transport=httpx.MockTransport(handler))
    report = asyncio.run(IntegrationChecker(_fake_container(settings, registry=registry)).run(probe_openapi=True))
    kosis = next(k for k in report.openapi if k.env == "KOSIS_API_KEY")
    assert kosis.status == "error" and kosis.sources[0].code == "UPSTREAM_FAILED"
    assert "방화벽" in (kosis.hint or "")
    assert report.overall == "error"
    assert "kosis-secret" not in report.model_dump_json()
