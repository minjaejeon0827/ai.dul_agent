"""주제 분류기 양자화 실험: FP32 → PTQ(동적) / PTQ(정적) / QAT 비교.

Part 4 참고 자료의 양자화 절차를 그대로 따릅니다.
- PTQ 동적: quantize_dynamic(nn.Linear → qint8). 보정 데이터 불필요.
- PTQ 정적: QuantStub/DeQuantStub + Linear·ReLU 융합 + 보정(calibration) 후 convert.
- QAT: fuse_modules_qat → prepare_qat(fbgemm) → 짧은 미세조정 → convert.
- 측정: 모델 크기(직렬화 바이트), 지연시간(워밍업 후 단건·배치), 정확도·macro-F1, FP32 와의 예측 일치율.

ONNX·TensorRT·Triton 은 사용 금지이므로 PyTorch eager 양자화 + TorchScript 저장만 씁니다.

실행:
    python -m quantization.run_quantization            # 결과: models/topic_clf/*.pt, reports/quantization_report.{json,md}
"""

from __future__ import annotations

import copy
import io
import json
import logging
import time
import warnings
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.ao import quantization as tq

from app.rag.topic_classifier import TOPICS, HashingFeaturizer
from quantization.topic_data import build_splits, golden_examples, quote_label_examples

logger = logging.getLogger("quantization")
ROOT = Path(__file__).resolve().parents[1]
MODEL_DIR = ROOT / "models" / "topic_clf"
DIM = 4096
ENGINE = "x86" if "x86" in torch.backends.quantized.supported_engines else "fbgemm"


class TopicMLP(nn.Module):
    """2층 MLP. QuantStub/DeQuantStub 는 FP32 에서는 항등 함수입니다."""

    def __init__(self, dim: int = DIM, hidden: int = 256, n_classes: int = len(TOPICS)) -> None:
        """층을 만듭니다."""
        super().__init__()
        self.quant = tq.QuantStub()
        self.fc1 = nn.Linear(dim, hidden)
        self.relu = nn.ReLU()
        self.drop = nn.Dropout(0.2)
        self.fc2 = nn.Linear(hidden, n_classes)
        self.dequant = tq.DeQuantStub()

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """로짓을 반환합니다."""
        x = self.quant(x)
        x = self.relu(self.fc1(x))
        x = self.drop(x)
        x = self.fc2(x)
        return self.dequant(x)


def train(model: nn.Module, x: torch.Tensor, y: torch.Tensor, epochs: int, lr: float, seed: int = 7) -> None:
    """미니배치 학습(AdamW, 교차 엔트로피)."""
    torch.manual_seed(seed)
    opt = torch.optim.AdamW(model.parameters(), lr=lr, weight_decay=1e-4)
    loss_fn = nn.CrossEntropyLoss()
    model.train()
    try:
        for epoch in range(epochs):
            perm = torch.randperm(len(x))
            total = 0.0
            for i in range(0, len(x), 64):
                idx = perm[i:i + 64]
                opt.zero_grad()
                loss = loss_fn(model(x[idx]), y[idx])
                loss.backward()
                opt.step()
                total += float(loss) * len(idx)
            logger.info("epoch %s loss=%.4f", epoch + 1, total / len(x))
    finally:
        model.eval()


@torch.inference_mode()
def predict(model: nn.Module, x: torch.Tensor) -> np.ndarray:
    """argmax 예측."""
    return model(x).argmax(dim=-1).numpy()


def macro_f1(y_true: np.ndarray, y_pred: np.ndarray, n: int = len(TOPICS)) -> float:
    """클래스별 F1 의 평균."""
    f1s = []
    for c in range(n):
        tp = int(((y_pred == c) & (y_true == c)).sum())
        fp = int(((y_pred == c) & (y_true != c)).sum())
        fn = int(((y_pred != c) & (y_true == c)).sum())
        p = tp / (tp + fp) if tp + fp else 0.0
        r = tp / (tp + fn) if tp + fn else 0.0
        f1s.append(2 * p * r / (p + r) if p + r else 0.0)
    return float(np.mean(f1s))


def model_bytes(model: nn.Module) -> int:
    """state_dict 직렬화 크기(바이트)."""
    buf = io.BytesIO()
    torch.save(model.state_dict(), buf)
    return buf.getbuffer().nbytes


@torch.inference_mode()
def latency(model: nn.Module, sample: torch.Tensor, batch: torch.Tensor, warmup: int = 50, iters: int = 300) -> dict:
    """워밍업 후 단건·배치 지연시간(ms)."""
    for _ in range(warmup):
        model(sample)
        model(batch)
    singles = []
    for _ in range(iters):
        t0 = time.perf_counter()
        model(sample)
        singles.append((time.perf_counter() - t0) * 1000)
    batches = []
    for _ in range(max(iters // 10, 20)):
        t0 = time.perf_counter()
        model(batch)
        batches.append((time.perf_counter() - t0) * 1000)
    return {"single_mean_ms": round(float(np.mean(singles)), 4), "single_p95_ms": round(float(np.percentile(singles, 95)), 4),
            f"batch{len(batch)}_mean_ms": round(float(np.mean(batches)), 4)}


def ptq_dynamic(fp32: nn.Module) -> nn.Module:
    """동적 PTQ: 가중치 int8, 활성값은 실행 중 동적 양자화."""
    return tq.quantize_dynamic(copy.deepcopy(fp32).eval(), {nn.Linear}, dtype=torch.qint8)


def ptq_static(fp32: nn.Module, calib: torch.Tensor) -> nn.Module:
    """정적 PTQ: 융합 → 관찰자 삽입 → 보정 → 변환."""
    m = copy.deepcopy(fp32).eval()
    m.qconfig = tq.get_default_qconfig(ENGINE)
    tq.fuse_modules(m, [["fc1", "relu"]], inplace=True)
    tq.prepare(m, inplace=True)
    with torch.inference_mode():
        for i in range(0, len(calib), 128):
            m(calib[i:i + 128])
    return tq.convert(m, inplace=False)


def qat(fp32: nn.Module, x: torch.Tensor, y: torch.Tensor, epochs: int = 3) -> nn.Module:
    """QAT: 가짜 양자화(fake-quant)를 넣고 미세조정한 뒤 변환."""
    m = copy.deepcopy(fp32)
    m.train()
    m.qconfig = tq.get_default_qat_qconfig(ENGINE)
    tq.fuse_modules_qat(m, [["fc1", "relu"]], inplace=True)
    tq.prepare_qat(m, inplace=True)
    train(m, x, y, epochs=epochs, lr=2e-4)
    m.eval()
    return tq.convert(m, inplace=False)


def save_torchscript(model: nn.Module, example: torch.Tensor, path: Path) -> int:
    """TorchScript(trace)로 저장하고 파일 크기를 돌려줍니다."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        traced = torch.jit.trace(model, example)
        traced.save(str(path))
    return path.stat().st_size


def main() -> int:
    """실험 전체를 실행하고 보고서를 씁니다."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    torch.backends.quantized.engine = ENGINE
    torch.set_num_threads(1)  # 지연시간 비교를 공정하게(단일 스레드)
    try:
        splits = build_splits()
        feat = HashingFeaturizer(DIM)
        extra = quote_label_examples(ROOT / "data" / "quotes" / "quotes.json")
        train_rows = splits["train"] + extra
        x_tr = torch.from_numpy(feat.transform([s for s, _ in train_rows]))
        y_tr = torch.tensor([l for _, l in train_rows])
        x_te = torch.from_numpy(feat.transform([s for s, _ in splits["test"]]))
        y_te = np.array([l for _, l in splits["test"]])
        golden = golden_examples(ROOT / "data" / "golden" / "golden_quotes.json")
        x_go = torch.from_numpy(feat.transform([s for s, _ in golden]))

        fp32 = TopicMLP()
        train(fp32, x_tr, y_tr, epochs=8, lr=1e-3)

        variants = {
            "fp32": fp32,
            "ptq_dynamic": ptq_dynamic(fp32),
            "ptq_static": ptq_static(fp32, x_tr[:1024]),
            "qat": qat(fp32, x_tr, y_tr),
        }
        MODEL_DIR.mkdir(parents=True, exist_ok=True)
        fp32_pred = predict(fp32, x_te)
        sample, batch = x_te[:1], x_te[:256]
        rows = {}
        for name, model in variants.items():
            pred = predict(model, x_te)
            go_pred = predict(model, x_go)
            go_acc = float(np.mean([p in labels for p, (_, labels) in zip(go_pred, golden)])) if golden else None
            file_size = save_torchscript(model, sample, MODEL_DIR / f"{name}.pt")
            rows[name] = {
                "state_dict_bytes": model_bytes(model),
                "torchscript_bytes": file_size,
                "test_accuracy": round(float((pred == y_te).mean()), 4),
                "test_macro_f1": round(macro_f1(y_te, pred), 4),
                "golden_top1_in_expected": round(go_acc, 4) if go_acc is not None else None,
                "agreement_with_fp32": round(float((pred == fp32_pred).mean()), 4),
                **latency(model, sample, batch),
            }
            logger.info("%s %s", name, rows[name])
        base = rows["fp32"]
        for name, r in rows.items():
            r["size_ratio_vs_fp32"] = round(r["state_dict_bytes"] / base["state_dict_bytes"], 3)
            r["speedup_single_vs_fp32"] = round(base["single_mean_ms"] / r["single_mean_ms"], 2)
        (MODEL_DIR / "meta.json").write_text(json.dumps(
            {"topics": TOPICS, "dim": DIM, "featurizer": "kiwi-content+bigram+syllable-bigram md5-hash l2", "engine": ENGINE,
             "torch": torch.__version__, "recommended": "ptq_dynamic.pt"}, ensure_ascii=False, indent=1), encoding="utf-8")
        report = {"engine": ENGINE, "torch": torch.__version__, "threads": 1,
                  "data": {"train": len(train_rows), "train_from_quote_labels": len(extra), "test(unseen phrases)": len(splits["test"]), "golden": len(golden)},
                  "results": rows}
        out = ROOT / "reports"
        out.mkdir(exist_ok=True)
        (out / "quantization_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        lines = ["# 주제 분류기 양자화 결과", "", f"- 엔진: `{ENGINE}`, torch {torch.__version__}, 단일 스레드 CPU",
                 f"- 데이터: 학습 {len(train_rows)}(문구 라벨 {len(extra)} 포함) / 테스트(학습에 없던 상황 구문) {len(splits['test'])} / 골든셋 {len(golden)}", "",
                 "| 모델 | 크기(KB) | 크기비 | 정확도 | macro-F1 | 골든 top1 | FP32 일치 | 단건(ms) | 단건 p95 | 배치256(ms) | 속도비 |",
                 "|---|---|---|---|---|---|---|---|---|---|---|"]
        for name, r in rows.items():
            lines.append(f"| {name} | {r['state_dict_bytes']/1024:.0f} | {r['size_ratio_vs_fp32']} | {r['test_accuracy']:.3f} | "
                         f"{r['test_macro_f1']:.3f} | {r['golden_top1_in_expected']} | {r['agreement_with_fp32']:.3f} | "
                         f"{r['single_mean_ms']:.3f} | {r['single_p95_ms']:.3f} | {r['batch256_mean_ms']:.3f} | {r['speedup_single_vs_fp32']} |")
        (out / "quantization_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        print("\n".join(lines))
        return 0
    except Exception:
        logger.exception("양자화 실험 실패")
        return 1
    finally:
        logger.info("양자화 실험 종료")


if __name__ == "__main__":
    raise SystemExit(main())
