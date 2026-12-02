"""스크린샷(1920x940) + 하단 자막 띠(140px) → 1920x1080 프레임(JPEG q92)."""
import os
from pathlib import Path
TOOLS = Path(__file__).resolve().parent
WORK = Path(os.environ.get("DEMO_WORK", TOOLS / "work"))
import sys
from PIL import Image, ImageDraw, ImageFont
sys.path.insert(0, str(TOOLS))
from segments import SEGMENTS

FONT = "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"
INK, WHITE, CRAYON = (31, 43, 77), (255, 255, 255), (255, 197, 49)
font = ImageFont.truetype(FONT, 34, index=1)


def wrap(text, max_w):
    lines, cur = [], ""
    for word in text.split(" "):
        cand = f"{cur} {word}".strip()
        if font.getlength(cand) <= max_w:
            cur = cand
        else:
            lines.append(cur)
            cur = word
    lines.append(cur)
    return lines


(WORK / "frames").mkdir(parents=True, exist_ok=True)
for i, (scene, shot, caption, _speech) in enumerate(SEGMENTS):
    canvas = Image.new("RGB", (1920, 1080), INK)
    canvas.paste(Image.open(WORK / "shots" / f"{shot}.jpg").convert("RGB"), (0, 0))
    d = ImageDraw.Draw(canvas)
    d.rectangle((0, 940, 1920, 946), fill=CRAYON)       # 크레파스 노랑 구분선
    lines = wrap(caption, 1720)
    assert len(lines) <= 2, (shot, lines)
    lh = 50
    y = 946 + (134 - lh * len(lines)) // 2 - 2
    for line in lines:
        w = d.textlength(line, font=font)
        d.text(((1920 - w) / 2, y), line, font=font, fill=WHITE)
        y += lh
    canvas.save(WORK / "frames" / f"seg{i:02d}.jpg", quality=92)
print("ok", len(SEGMENTS))
