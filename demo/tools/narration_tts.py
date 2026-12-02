"""해설 음성 합성 — 서비스 밖 영상 제작 도구.

주의: sherpa-onnx(ONNX Runtime)를 씁니다. 과제의 ONNX 사용 금지는 서비스 구현에 대한 것이므로,
이 스크립트는 서비스 코드·requirements 와 분리된 별도 가상환경에서만 실행합니다(demo/README.md).
"""
import os
from pathlib import Path
TOOLS = Path(__file__).resolve().parent
WORK = Path(os.environ.get("DEMO_WORK", TOOLS / "work"))
import json, sys
import numpy as np, sherpa_onnx, soundfile as sf
sys.path.insert(0, str(TOOLS))
from segments import SEGMENTS
M = os.environ.get("KO_TTS_MODEL", "/tmp/tts/vits-mimic3-ko_KO-kss_low")
tts = sherpa_onnx.OfflineTts(sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(
    vits=sherpa_onnx.OfflineTtsVitsModelConfig(model=f"{M}/ko_KO-kss_low.onnx", tokens=f"{M}/tokens.txt",
                                               data_dir=f"{M}/espeak-ng-data", length_scale=1.05),
    num_threads=2), max_num_sentences=2))
(WORK / "audio").mkdir(parents=True, exist_ok=True)
meta = []
for i, (scene, shot, caption, speech) in enumerate(SEGMENTS):
    a = tts.generate(speech, sid=0, speed=1.0)
    x = np.asarray(a.samples, dtype=np.float32)
    x = x / max(1e-6, float(np.max(np.abs(x)))) * 0.89   # 피크 정규화
    path = str(WORK / "audio" / f"seg{i:02d}.wav")
    sf.write(path, x, a.sample_rate, subtype="PCM_16")
    meta.append({"i": i, "scene": scene, "shot": shot, "sec": len(x) / a.sample_rate, "sr": a.sample_rate})
    print(i, shot, round(len(x) / a.sample_rate, 2))
json.dump(meta, open(WORK / "audio" / "meta.json", "w"), indent=1)
