"""XML → JSON(dict) 변환기 — 공공 Open API 응답 정규화용.

보안(KISA Python 시큐어코딩 가이드 "부적절한 XML 외부 개체 참조"):
    표준 ``xml.etree`` 대신 ``defusedxml`` 을 사용해 외부 엔티티(XXE), 엔티티 폭탄(Billion Laughs),
    외부 DTD 참조를 모두 차단합니다.

변환 규칙:
    - 요소 → 키, 텍스트 → 값(숫자 문자열은 그대로 문자열 유지: 우편번호·코드의 앞자리 0 보존)
    - 같은 이름의 형제 요소가 2개 이상이면 리스트
    - 속성은 ``@속성명`` 키
"""

from __future__ import annotations

import logging
from typing import Any

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

logger = logging.getLogger(__name__)

MAX_XML_BYTES = 5 * 1024 * 1024


class XmlConversionError(ValueError):
    """XML 변환 실패."""


def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _element_to_obj(elem: Any) -> Any:
    children = list(elem)
    attrs = {f"@{_strip_ns(k)}": v for k, v in elem.attrib.items()}
    text = (elem.text or "").strip()
    if not children:
        if attrs:
            return {**attrs, "#text": text} if text else attrs
        return text
    result: dict[str, Any] = dict(attrs)
    for child in children:
        key = _strip_ns(child.tag)
        value = _element_to_obj(child)
        if key in result:
            if not isinstance(result[key], list):
                result[key] = [result[key]]
            result[key].append(value)
        else:
            result[key] = value
    if text:
        result["#text"] = text
    return result


def xml_to_json(xml_text: str | bytes) -> dict[str, Any]:
    """XML 문자열을 안전하게 파싱해 dict 로 변환합니다.

    Args:
        xml_text: XML 문자열 또는 바이트.

    Returns:
        ``{루트태그: 내용}`` 형태의 dict.

    Raises:
        XmlConversionError: 크기 초과, 금지된 구문(DTD/엔티티), 문법 오류.
    """
    raw = xml_text.encode("utf-8") if isinstance(xml_text, str) else xml_text
    if len(raw) > MAX_XML_BYTES:
        raise XmlConversionError("XML 응답이 너무 큽니다.")
    try:
        root = SafeET.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
        return {_strip_ns(root.tag): _element_to_obj(root)}
    except DefusedXmlException as exc:
        logger.warning("위험한 XML 구문 차단: %s", type(exc).__name__)
        raise XmlConversionError("허용되지 않은 XML 구문(DTD/엔티티)이 포함되어 있습니다.") from exc
    except Exception as exc:
        raise XmlConversionError("XML 형식이 올바르지 않습니다.") from exc


def extract_items(data: dict[str, Any]) -> tuple[list[dict], int | None, str | None]:
    """공공데이터포털 표준 응답(response/header/body/items/item)에서 목록·총건수·결과코드를 꺼냅니다.

    JSON·XML 변환 결과 모두에 쓸 수 있도록 여러 형태를 허용합니다.

    Returns:
        (items, total_count, result_code)
    """
    node: Any = data.get("response", data)
    header = node.get("header", {}) if isinstance(node, dict) else {}
    body = node.get("body", node) if isinstance(node, dict) else {}
    result_code = header.get("resultCode") if isinstance(header, dict) else None
    items: Any = []
    total = None
    if isinstance(body, dict):
        total_raw = body.get("totalCount") or body.get("totalCnt")
        total = int(total_raw) if str(total_raw or "").isdigit() else None
        items = body.get("items", body.get("data", body.get("item", [])))
        if isinstance(items, dict):
            items = items.get("item", items)
    elif isinstance(body, list):
        items = body
    if isinstance(items, dict):
        items = [items]
    if not isinstance(items, list):
        items = []
    return [i for i in items if isinstance(i, dict)], total, result_code
