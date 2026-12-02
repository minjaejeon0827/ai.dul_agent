"""장면별 인코딩 → concat(-c copy) → 해설 음성 합치기(-c:v copy) → GIF."""
import os
from pathlib import Path
TOOLS = Path(__file__).resolve().parent
WORK = Path(os.environ.get("DEMO_WORK", TOOLS / "work"))
import json, math, os, subprocess, sys
from itertools import groupby
import numpy as np, soundfile as sf

W = str(WORK)
FPS, LEAD, TAIL, FADE = 30, 0.35, 0.55, 0.3
meta = json.load(open(f"{W}/audio/meta.json"))
os.makedirs(f"{W}/scenes", exist_ok=True)

# 구간 길이(프레임 단위로 맞춤) — 음성 앞뒤 여백 포함
for m in meta:
    m["frames"] = math.ceil((m["sec"] + LEAD + TAIL) * FPS)
    m["dur"] = m["frames"] / FPS

def run(cmd):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stderr[-2000:]); sys.exit(1)

scene_files = []
for scene, segs in groupby(meta, key=lambda m: m["scene"]):
    segs = list(segs)
    total = sum(s["dur"] for s in segs)
    cmd = ["ffmpeg", "-y", "-loglevel", "error"]
    for s in segs:
        cmd += ["-framerate", str(FPS), "-i", f"{W}/frames/seg{s['i']:02d}.jpg"]
    parts = []
    for k, s in enumerate(segs):
        parts.append(f"[{k}:v]format=yuv420p,loop=-1:1,trim=end_frame={s['frames']},setpts=PTS-STARTPTS[v{k}]")
    chain = "".join(f"[v{k}]" for k in range(len(segs)))
    fade = (f"fade=t=in:st=0:d={FADE}:color=0xF2F5F3,"
            f"fade=t=out:st={total - FADE:.3f}:d={FADE}:color=0xF2F5F3")
    graph = ";".join(parts) + f";{chain}concat=n={len(segs)}:v=1:a=0,{fade}[out]"
    tmp, final = f"{W}/scenes/scene{scene:02d}.tmp.mp4", f"{W}/scenes/scene{scene:02d}.mp4"
    run(cmd + ["-filter_complex", graph, "-map", "[out]", "-r", str(FPS), "-c:v", "libx264", "-crf", "18",
               "-preset", "veryfast", "-pix_fmt", "yuv420p", "-movflags", "+faststart", tmp])
    os.replace(tmp, final)
    scene_files.append(final)
    print("scene", scene, f"{total:.2f}s", len(segs), "segments")

with open(f"{W}/scenes/list.txt", "w") as f:
    f.writelines(f"file '{p}'\n" for p in scene_files)
run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", f"{W}/scenes/list.txt", "-c", "copy",
     f"{W}/scenes/video.tmp.mp4"])
os.replace(f"{W}/scenes/video.tmp.mp4", f"{W}/scenes/video.mp4")

# 해설 트랙: 구간 시작 + LEAD 에 음성 배치
sr = meta[0]["sr"]
total = sum(m["dur"] for m in meta)
track = np.zeros(int(math.ceil(total * sr)) + sr, dtype=np.float32)
t = 0.0
for m in meta:
    x, _ = sf.read(f"{W}/audio/seg{m['i']:02d}.wav", dtype="float32")
    start = int(round((t + LEAD) * sr))
    track[start:start + len(x)] += x
    t += m["dur"]
sf.write(f"{W}/audio/narration.wav", track[: int(round(total * sr))], sr, subtype="PCM_16")
print("total", round(total, 2), "s")
