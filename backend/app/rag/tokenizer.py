"""한국어 형태소 분석기(Kiwi) 래퍼.

- BM25 희소 검색, 오프라인 해싱 임베딩, 주제 힌트 추출, 크롤링 중복 제거에 공통으로 씁니다.
- Kiwi 는 모델 로딩에 약 1초가 걸리므로 싱글톤으로 한 번만 만듭니다(lifespan 에서 예열).
"""

from __future__ import annotations

import logging
import threading
from functools import lru_cache

from kiwipiepy import Kiwi

logger = logging.getLogger(__name__)

# 검색에 의미 있는 품사: 일반/고유명사, 동사, 형용사, 어근, 외국어, 한자, 수사, 일반부사
CONTENT_TAGS = {"NNG", "NNP", "VV", "VA", "XR", "SL", "SH", "NR", "MAG", "VV-R", "VA-R", "VV-I", "VA-I"}
_STOP = {"하", "있", "되", "않", "없", "같", "보", "이", "것", "수", "좀", "너무", "그냥", "정말", "진짜"}


class KoreanTokenizer:
    """Kiwi 기반 토크나이저(싱글톤)."""

    _instance: "KoreanTokenizer | None" = None
    _lock = threading.Lock()

    def __init__(self) -> None:
        self._kiwi = Kiwi()
        self._call_lock = threading.Lock()  # Kiwi 객체를 여러 스레드에서 동시에 쓰지 않도록 보호
        logger.info("Kiwi 형태소 분석기 로드 완료")

    @classmethod
    def instance(cls) -> "KoreanTokenizer":
        """싱글톤 인스턴스를 반환합니다."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def morphs(self, text: str) -> list[tuple[str, str]]:
        """(형태, 품사) 목록을 반환합니다.

        Args:
            text: 입력 문장.

        Returns:
            형태소 목록. 분석 실패 시 공백 분리 결과로 대체합니다.
        """
        try:
            with self._call_lock:
                return [(t.form, t.tag) for t in self._kiwi.tokenize(text)]
        except Exception:
            logger.exception("형태소 분석 실패 — 공백 분리로 대체")
            return [(w, "UNK") for w in text.split()]

    def content_tokens(self, text: str) -> list[str]:
        """검색용 내용어 토큰(어간 원형 포함)을 반환합니다."""
        tokens: list[str] = []
        for form, tag in self.morphs(text):
            if tag in CONTENT_TAGS and form not in _STOP and len(form) >= 1:
                tokens.append(form.lower())
        return tokens

    def nouns(self, text: str) -> list[str]:
        """명사만 추출합니다(힌트 키워드 추출용)."""
        return [form for form, tag in self.morphs(text) if tag in {"NNG", "NNP"}]


@lru_cache(maxsize=2048)
def cached_content_tokens(text: str) -> tuple[str, ...]:
    """자주 반복되는 문서·질의의 토큰화를 캐시합니다."""
    return tuple(KoreanTokenizer.instance().content_tokens(text))
