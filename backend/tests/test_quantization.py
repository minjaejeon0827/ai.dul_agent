"""양자화 모델: 특징 추출 결정성, int8 TorchScript 로딩·추론, 크기 축소 확인."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from app.rag.topic_classifier import HashingFeaturizer, TopicClassifier

MODEL_DIR = Path(__file__).resolve().parents[1] / "models" / "topic_clf"


def test_featurizer_is_deterministic_and_normalized():
    f = HashingFeaturizer(4096)
    a = f.transform(["시험 성적이 떨어져서 속상하다고 함."])
    b = f.transform(["시험 성적이 떨어져서 속상하다고 함."])
    assert np.array_equal(a, b)
    assert abs(float(np.linalg.norm(a[0])) - 1.0) < 1e-5


@pytest.mark.skipif(not (MODEL_DIR / "ptq_dynamic.pt").exists(), reason="python -m quantization.run_quantization 먼저 실행")
def test_int8_model_loads_and_predicts_known_topic():
    clf = TopicClassifier(MODEL_DIR / "ptq_dynamic.pt", threshold=0.0)
    top = clf.predict("친구랑 크게 싸워서 단톡방에서도 말을 못 하겠다고 함.")
    assert top and top[0][0] == "FRIEND"
    assert (MODEL_DIR / "ptq_dynamic.pt").stat().st_size < (MODEL_DIR / "fp32.pt").stat().st_size * 0.5
