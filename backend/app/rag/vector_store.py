"""FAISS 벡터 저장소.

FAISS 를 선택한 이유(Chroma 대신):
    chromadb 1.5.x 는 설치 시 ``onnxruntime`` 을 필수 의존성으로 끌어옵니다.
    프로젝트에서 ONNX 사용이 금지되어 있으므로, 순수 C++/파이썬 바인딩인 ``faiss-cpu`` 를 씁니다.
    문구 100~150건 규모에서는 정확 검색(IndexFlatIP)이 가장 단순하고 결과가 재현 가능합니다.

보안(AI 보안 안내서 3.4.8 벡터·임베딩 취약점):
    - 인덱스에는 사람이 검수한 문구(servable)만 넣습니다(외부 문서 주입 경로 없음).
    - 인덱스 파일과 함께 문구 ID 목록 해시(manifest)를 저장해 변조 여부를 확인합니다.
"""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path

import faiss
import numpy as np

logger = logging.getLogger(__name__)


class FaissVectorStore:
    """문구 ID ↔ FAISS 벡터 매핑 저장소.

    Attributes:
        dimension: 벡터 차원.
        ids: FAISS 내부 순번에 대응하는 문구 ID 목록.
    """

    def __init__(self, dimension: int) -> None:
        self.dimension = dimension
        self.index = faiss.IndexFlatIP(dimension)
        self.ids: list[str] = []

    def add(self, ids: list[str], vectors: np.ndarray) -> None:
        """벡터를 추가합니다.

        Args:
            ids: 문구 ID 목록.
            vectors: (N, D) L2 정규화된 float32 행렬.

        Raises:
            ValueError: 개수·차원이 맞지 않는 경우.
        """
        if vectors.shape != (len(ids), self.dimension):
            raise ValueError(f"벡터 shape 불일치: {vectors.shape} vs ({len(ids)}, {self.dimension})")
        self.index.add(np.ascontiguousarray(vectors, dtype=np.float32))
        self.ids.extend(ids)

    def search(self, query: np.ndarray, k: int) -> list[tuple[str, float]]:
        """코사인 유사도(내적) 상위 k 개를 반환합니다."""
        if self.index.ntotal == 0:
            return []
        k = min(k, self.index.ntotal)
        scores, idx = self.index.search(np.ascontiguousarray(query[None, :], dtype=np.float32), k)
        return [(self.ids[i], float(s)) for s, i in zip(scores[0], idx[0]) if i >= 0]

    def manifest_hash(self) -> str:
        """문구 ID 목록의 SHA-256 (무결성 확인용)."""
        return hashlib.sha256("|".join(self.ids).encode()).hexdigest()

    def save(self, directory: Path, embedding_name: str, content_hash: str = "") -> None:
        """인덱스와 매니페스트(ID·내용 해시)를 저장합니다."""
        directory.mkdir(parents=True, exist_ok=True)
        faiss.write_index(self.index, str(directory / "quotes.faiss"))
        manifest = {"ids": self.ids, "dimension": self.dimension, "embedding": embedding_name,
                    "sha256": self.manifest_hash(), "content_sha256": content_hash}
        (directory / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        logger.info("FAISS 인덱스 저장 %d건 -> %s", len(self.ids), directory)

    @classmethod
    def load(cls, directory: Path, expected_embedding: str, content_hash: str = "") -> "FaissVectorStore | None":
        """저장된 인덱스를 불러옵니다. 임베딩 종류가 다르거나 변조되면 None.

        Args:
            directory: 인덱스 폴더.
            expected_embedding: 현재 임베딩 전략 이름.

        Returns:
            FaissVectorStore 또는 None(재생성 필요).
        """
        try:
            manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
            if content_hash and manifest.get("content_sha256") != content_hash:
                logger.info("문구 내용 변경 감지 — 인덱스 재생성")
                return None
            if manifest.get("embedding") != expected_embedding:
                logger.info("임베딩 종류 변경 감지 — 인덱스 재생성 필요")
                return None
            store = cls(int(manifest["dimension"]))
            store.index = faiss.read_index(str(directory / "quotes.faiss"))
            store.ids = list(manifest["ids"])
            if store.manifest_hash() != manifest.get("sha256") or store.index.ntotal != len(store.ids):
                logger.error("FAISS 인덱스 무결성 검증 실패 — 재생성합니다.")
                return None
            return store
        except FileNotFoundError:
            return None
        except Exception:
            logger.exception("FAISS 인덱스 로드 실패")
            return None
