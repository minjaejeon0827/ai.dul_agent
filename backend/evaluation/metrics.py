"""검색·생성 평가 지표 구현.

검색 지표
    - Hit Rate@k  : 상위 k 안에 정답 근거(관련 문구)가 1개 이상 있는 비율
    - Recall@k    : 정답 집합 중 상위 k 에 회수된 비율(정답 집합이 크면 낮게 나오는 것이 정상)
    - nRecall@k   : |정답∩상위k| / min(k, |정답|) — 정답 집합 크기 보정 재현율
    - MRR         : 첫 정답 순위의 역수 평균
    - all-hit@20  : 복수 주제 질문에서 모든 주제 그룹의 정답이 상위 20 안에 하나 이상 있는 비율
    - Context Precision : RAGAS 정의(순위 가중 정밀도, 상위 K=후보 수)
    - Context Recall    : 후보(K) 안 정답 회수율(nRecall@K)

생성 지표
    - Answer Correctness(선택 정답률), Status Accuracy(ok/no_result/blocked 일치), 주의 맥락 위반률, 반복률
    - Faithfulness(근거성 대리지표): 선정 이유의 내용어가 문구 의미·상황·요약에 근거하는 비율
    - Answer Relevance(대리지표): 선정 이유와 요약의 임베딩 코사인 유사도(0~1 스케일)
    - RAGAS-Score: Faithfulness·Answer Relevance·Context Precision·Context Recall 의 조화평균
    - ROUGE-1/ROUGE-L(Kiwi 토큰), BLEU(sacrebleu, Kiwi 토큰), BERTScore-F1(모델 가용 시)
"""

from __future__ import annotations

import logging
import statistics
from collections.abc import Sequence

import numpy as np

logger = logging.getLogger(__name__)


def hit_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    return 1.0 if any(r in relevant for r in ranked[:k]) else 0.0


def recall_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    return len(set(ranked[:k]) & relevant) / len(relevant) if relevant else 0.0


def normalized_recall_at_k(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    return len(set(ranked[:k]) & relevant) / min(k, len(relevant)) if relevant else 0.0


def reciprocal_rank(ranked: Sequence[str], relevant: set[str]) -> float:
    for i, r in enumerate(ranked, start=1):
        if r in relevant:
            return 1.0 / i
    return 0.0


def all_hit(ranked: Sequence[str], groups: list[list[str]], k: int = 20) -> float:
    top = set(ranked[:k])
    return 1.0 if groups and all(top & set(g) for g in groups) else 0.0


def context_precision(ranked: Sequence[str], relevant: set[str], k: int) -> float:
    """RAGAS Context Precision@K = Σ(precision@i × v_i) / (정답 수 in top-K)."""
    top = list(ranked[:k])
    hits = 0
    total = 0.0
    for i, r in enumerate(top, start=1):
        if r in relevant:
            hits += 1
            total += hits / i
    return total / hits if hits else 0.0


def harmonic_mean(values: Sequence[float]) -> float:
    vals = [max(v, 1e-9) for v in values]
    return len(vals) / sum(1 / v for v in vals)


def percentile(values: Sequence[float], q: float) -> float:
    return float(np.percentile(np.asarray(values, dtype=float), q)) if values else 0.0


def mean(values: Sequence[float]) -> float:
    return float(statistics.fmean(values)) if values else 0.0


class KiwiTokenizerForRouge:
    """rouge_score 기본 토크나이저는 한글을 지워 버리므로 Kiwi 토크나이저를 주입합니다."""

    def tokenize(self, text: str) -> list[str]:  # noqa: D401
        from app.rag.tokenizer import KoreanTokenizer

        return [f for f, t in KoreanTokenizer.instance().morphs(text) if not t.startswith(("S", "J", "E"))]


def rouge_scores(hyps: list[str], refs: list[str]) -> dict[str, float]:
    """ROUGE-1/ROUGE-L F1 평균."""
    from rouge_score import rouge_scorer

    scorer = rouge_scorer.RougeScorer(["rouge1", "rougeL"], tokenizer=KiwiTokenizerForRouge())
    r1, rl = [], []
    for h, r in zip(hyps, refs):
        s = scorer.score(r, h)
        r1.append(s["rouge1"].fmeasure)
        rl.append(s["rougeL"].fmeasure)
    return {"rouge1_f1": mean(r1), "rougeL_f1": mean(rl)}


def bleu_score(hyps: list[str], refs: list[str]) -> float:
    """Kiwi 형태소로 띄어 쓴 뒤 sacrebleu corpus BLEU(0~100)."""
    import sacrebleu

    tok = KiwiTokenizerForRouge()
    h = [" ".join(tok.tokenize(x)) for x in hyps]
    r = [" ".join(tok.tokenize(x)) for x in refs]
    return float(sacrebleu.corpus_bleu(h, [r], tokenize="none").score)


def bertscore_f1(hyps: list[str], refs: list[str]) -> float | None:
    """BERTScore-F1. 모델(klue/bert-base 등)을 받을 수 없는 오프라인 환경이면 None."""
    try:
        from bert_score import score  # type: ignore

        _, _, f1 = score(hyps, refs, model_type="klue/bert-base", num_layers=9, lang="ko", verbose=False)
        return float(f1.mean())
    except Exception as exc:
        logger.info("BERTScore 생략: %s", type(exc).__name__)
        return None
