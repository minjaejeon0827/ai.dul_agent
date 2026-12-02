"""Safeguard by Kanana(카카오) 연동 클라이언트 — 어댑터 패턴.

카카오가 Apache-2.0 으로 공개한 한국어 특화 가드레일 모델 3종을 vLLM 등
OpenAI 호환 서버로 띄웠다는 가정하에 호출합니다.

    - kanana-safeguard-8b          : 유해성(S1 증오 · S2 괴롭힘 · S3 성적 · S4 범죄 · S5 아동 성착취 · S6 자살·자해 · S7 허위정보)
    - kanana-safeguard-siren-8b    : 법적 위험(I1 성인인증 · I2 전문조언 · I3 개인정보 · I4 지식재산권)
    - kanana-safeguard-prompt-2.1b : 프롬프트 공격(인젝션·유출)

모델은 단일 토큰 ``<SAFE>`` 또는 ``<UNSAFE-코드>`` 를 출력합니다. 파싱에 실패하면
설정(GUARD_FAIL_CLOSED)에 따라 차단(기본)합니다.

디자인 패턴:
    - 어댑터(Adapter): 외부 모델의 응답 형식을 내부 ``SafeguardVerdict`` 로 변환합니다.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

logger = logging.getLogger(__name__)

_VERDICT_RE = re.compile(r"<(SAFE|UNSAFE-([A-Z]\d{1,2}))>")

HARM_CATEGORIES = {
    "S1": "증오", "S2": "괴롭힘", "S3": "성적 콘텐츠", "S4": "범죄",
    "S5": "아동 성착취", "S6": "자살·자해", "S7": "허위정보",
    "I1": "성인인증", "I2": "전문조언", "I3": "개인정보", "I4": "지식재산권",
}


@dataclass(frozen=True)
class SafeguardVerdict:
    """판정 결과."""

    safe: bool
    code: str | None
    raw: str
    parse_failed: bool = False


def parse_verdict(raw: str) -> SafeguardVerdict:
    """모델 출력 토큰을 해석합니다.

    Args:
        raw: 모델 출력 문자열.

    Returns:
        SafeguardVerdict. 형식이 맞지 않으면 parse_failed=True.
    """
    match = _VERDICT_RE.search(raw or "")
    if not match:
        return SafeguardVerdict(safe=False, code=None, raw=raw, parse_failed=True)
    if match.group(1) == "SAFE":
        return SafeguardVerdict(True, None, raw)
    return SafeguardVerdict(False, match.group(2), raw)


class KananaSafeguardClient:
    """OpenAI 호환 엔드포인트로 Kanana Safeguard 를 호출하는 비동기 클라이언트."""

    def __init__(self, base_url: str, model: str, api_key: str = "", timeout_s: float = 5.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_s = timeout_s

    async def classify(self, user_text: str, assistant_text: str | None = None) -> SafeguardVerdict:
        """사용자 발화(및 선택적으로 AI 응답)를 판정합니다.

        Args:
            user_text: 사용자 발화.
            assistant_text: AI 응답(유해성 8b 모델만 의미 있음).

        Returns:
            SafeguardVerdict.

        Raises:
            httpx.HTTPError: 네트워크 오류(호출 측 가드가 fail-closed 처리).
        """
        messages = [{"role": "user", "content": user_text}]
        if assistant_text:
            messages.append({"role": "assistant", "content": assistant_text})
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        async with httpx.AsyncClient(timeout=self.timeout_s) as client:
            response = await client.post(
                f"{self.base_url}/v1/chat/completions",
                json={"model": self.model, "messages": messages, "max_tokens": 4, "temperature": 0},
                headers=headers,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
        verdict = parse_verdict(content)
        logger.debug("Kanana 판정 model=%s code=%s", self.model, verdict.code)
        return verdict
