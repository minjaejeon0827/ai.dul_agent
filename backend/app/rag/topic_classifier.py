"""경량 주제 분류기(선택 기능) — 학습·양자화는 backend/quantization/ 에서 합니다.

규칙 기반 맥락 분석이 주제를 못 찾았을 때만 '보조 신호'로 주제 힌트를 더합니다.
범위 밖 판정(out_of_scope)·위기 판정은 바꾸지 않습니다(안전 판단은 규칙이 우선).

- 입력 특징: Kiwi 내용어 + 내용어 바이그램 + 음절 바이그램 → 고정 해싱(MD5) → L2 정규화 (학습·서빙이 같은 함수 사용)
- 모델: TorchScript 로 저장한 int8 양자화 MLP(ONNX·TensorRT 미사용)
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from pathlib import Path

import numpy as np

logger = logging.getLogger(__name__)

TOPICS = ["STUDY", "CAREER", "FRIEND", "FAMILY", "SELF", "EMOTION"]


class HashingFeaturizer:
    """프로세스마다 같은 결과를 내는 해싱 특징 추출기(Python hash() 미사용)."""

    def __init__(self, dim: int = 4096) -> None:
        """특징 차원을 정합니다."""
        self.dim = dim

    def _index(self, token: str) -> int:
        """토큰을 고정 해시 버킷으로 보냅니다."""
        return int(hashlib.md5(token.encode("utf-8"), usedforsecurity=False).hexdigest()[:8], 16) % self.dim

    def transform(self, texts: list[str]) -> np.ndarray:
        """문장 목록을 (N, dim) float32 행렬로 바꿉니다."""
        from app.rag.tokenizer import cached_content_tokens

        out = np.zeros((len(texts), self.dim), dtype=np.float32)
        try:
            for row, text in enumerate(texts):
                toks = list(cached_content_tokens(text))
                feats = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
                # 음절 바이그램: 처음 보는 활용형·합성어에도 일부 겹침이 생기도록
                compact = "".join(ch for ch in text if "가" <= ch <= "힣")
                feats += [f"#{compact[i:i + 2]}" for i in range(len(compact) - 1)]
                for tok in feats:
                    out[row, self._index(tok)] = 1.0
                norm = np.linalg.norm(out[row])
                if norm > 0:
                    out[row] /= norm
            return out
        finally:
            logger.debug("특징 추출 %s건", len(texts))


class TopicClassifier:
    """TorchScript 주제 분류기 래퍼(스레드 안전 추론)."""

    def __init__(self, model_path: Path, threshold: float = 0.6) -> None:
        """모델과 메타데이터를 읽습니다."""
        import torch

        self._torch = torch
        meta = json.loads((model_path.parent / "meta.json").read_text(encoding="utf-8"))
        self.topics: list[str] = meta["topics"]
        self.featurizer = HashingFeaturizer(meta["dim"])
        self.model = torch.jit.load(str(model_path), map_location="cpu")
        self.model.eval()
        self.threshold = threshold
        self._lock = threading.Lock()
        self.name = f"{model_path.stem}"
        logger.info("주제 분류기 로드: %s (threshold=%.2f)", model_path, threshold)

    def predict(self, text: str) -> list[tuple[str, float]]:
        """임계값 이상인 (주제, 확률) 목록을 확률 순으로 반환합니다."""
        try:
            x = self._torch.from_numpy(self.featurizer.transform([text]))
            with self._lock, self._torch.inference_mode():
                probs = self._torch.softmax(self.model(x), dim=-1)[0].tolist()
            ranked = sorted(zip(self.topics, probs), key=lambda kv: kv[1], reverse=True)
            return [(t, round(p, 3)) for t, p in ranked if p >= self.threshold][:2]
        except Exception:
            logger.exception("주제 분류 실패 — 보조 신호 없이 진행")
            return []


_instance: TopicClassifier | None = None
_lock = threading.Lock()


def load_topic_classifier(path: Path | None) -> TopicClassifier | None:
    """설정된 경로가 있으면 분류기를 한 번만 만듭니다(Singleton). 실패해도 서비스는 계속됩니다."""
    global _instance
    if path is None:
        return None
    try:
        with _lock:
            if _instance is None:
                _instance = TopicClassifier(path)
        return _instance
    except Exception:
        logger.exception("주제 분류기 로드 실패 — 규칙 기반만 사용")
        return None
