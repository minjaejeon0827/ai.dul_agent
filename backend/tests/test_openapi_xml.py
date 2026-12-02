"""Open API 연동: XML→JSON 변환, XXE·엔티티 폭탄 차단, 파라미터 화이트리스트, 키 미노출, 업스트림 오류 처리."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from app.core.errors import ServiceError
from app.openapi_clients.registry import OpenApiRegistry
from app.openapi_clients.xml_json import XmlConversionError, extract_items, xml_to_json
from tests.conftest import make_settings

XML_OK = """<?xml version="1.0" encoding="UTF-8"?>
<response><header><resultCode>00</resultCode><resultMsg>NORMAL SERVICE.</resultMsg></header>
<body><items><item><cnterNm>서울시청소년상담복지센터</cnterNm><telno>02-2285-1318</telno></item>
<item><cnterNm>부산시청소년상담복지센터</cnterNm><telno>051-804-5001</telno></item></items>
<numOfRows>10</numOfRows><pageNo>1</pageNo><totalCount>2</totalCount></body></response>"""

XXE = """<?xml version="1.0"?><!DOCTYPE r [<!ENTITY x SYSTEM "file:///etc/passwd">]><r>&x;</r>"""
BILLION_LAUGHS = """<?xml version="1.0"?><!DOCTYPE l [<!ENTITY a "aaaa"><!ENTITY b "&a;&a;&a;&a;">]><l>&b;</l>"""


def test_xml_is_converted_to_json_with_repeated_items_as_list():
    data = xml_to_json(XML_OK)
    items, total, code = extract_items(data)
    assert code == "00" and total == 2
    assert [i["cnterNm"] for i in items] == ["서울시청소년상담복지센터", "부산시청소년상담복지센터"]
    json.dumps(data, ensure_ascii=False)  # JSON 직렬화 가능


@pytest.mark.parametrize("payload", [XXE, BILLION_LAUGHS])
def test_dangerous_xml_is_rejected(payload):
    with pytest.raises(XmlConversionError):
        xml_to_json(payload)


def test_malformed_xml_is_rejected():
    with pytest.raises(XmlConversionError):
        xml_to_json("<a><b></a>")


def _registry(handler) -> OpenApiRegistry:
    import os

    os.environ["OPENAPI_OPERATIONS"] = json.dumps({"youth_center": "getTeenDscsnSrcnList"})
    settings = make_settings(data_go_kr_service_key="SECRET-SERVICE-KEY")
    return OpenApiRegistry(settings, transport=httpx.MockTransport(handler))


def test_xml_upstream_response_is_returned_as_json_and_key_is_not_leaked():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        return httpx.Response(200, text=XML_OK, headers={"Content-Type": "application/xml;charset=UTF-8"})

    result = asyncio.run(_registry(handler).fetch("youth_center", {"pageNo": "1", "ctpvNm": "서울"})).to_dict()
    assert result["source"] == "youth_center"
    assert result["items"][0]["cnterNm"] == "서울시청소년상담복지센터"
    assert "SECRET-SERVICE-KEY" in seen["url"]  # 업스트림에는 키를 붙이되
    assert "SECRET-SERVICE-KEY" not in json.dumps(result, ensure_ascii=False)  # 응답에는 노출하지 않음
    assert seen["url"].startswith("https://apis.data.go.kr/")


def test_unknown_or_malicious_params_are_rejected_before_any_call():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, text=XML_OK)

    reg = _registry(handler)
    with pytest.raises(ServiceError) as e1:
        asyncio.run(reg.fetch("youth_center", {"serviceKey": "attacker"}))
    assert e1.value.status_code == 422
    with pytest.raises(ServiceError):
        asyncio.run(reg.fetch("youth_center", {"ctpvNm": "서울' OR '1'='1"}))
    assert calls == []


def test_upstream_errors_become_502_not_500():
    reg = _registry(lambda request: httpx.Response(500, text="Internal Error with stack trace"))
    with pytest.raises(ServiceError) as exc:
        asyncio.run(reg.fetch("youth_center", {"pageNo": "1"}))
    assert exc.value.status_code == 502
    assert "stack trace" not in exc.value.message


def test_unconfigured_operation_is_a_clear_503():
    reg = _registry(lambda request: httpx.Response(200, text=XML_OK))
    with pytest.raises(ServiceError) as exc:
        asyncio.run(reg.fetch("kcps_survey", {"pageNo": "1"}))
    assert exc.value.status_code == 503


def test_all_thirteen_sources_are_registered():
    reg = _registry(lambda request: httpx.Response(200, text=XML_OK))
    assert len(reg.list_sources()) == 13
