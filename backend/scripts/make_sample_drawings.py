"""시연·평가용 예시 그림 12장 생성(자체 제작 — 저작권 문제 없음).

아이가 크레용으로 그린 듯한 굵고 흔들리는 선을 Pillow 로 그립니다.
결과: data/drawings/*.png, data/drawings/drawings.json (정답·시나리오 메타데이터)
"""

from __future__ import annotations

import json
import logging
import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
logger = logging.getLogger("make_sample_drawings")
OUT = Path(__file__).resolve().parents[1] / "data" / "drawings"
W, H = 800, 600
rng = random.Random(20261201)

COL = {
    "sky": (120, 190, 245), "blue": (40, 90, 210), "navy": (20, 25, 70), "sea": (50, 120, 230),
    "yellow": (250, 210, 40), "orange": (245, 140, 40), "red": (220, 45, 45), "green": (60, 170, 70),
    "dgreen": (30, 120, 50), "brown": (130, 80, 40), "pink": (245, 150, 190), "purple": (140, 80, 200),
    "black": (30, 30, 30), "white": (255, 255, 255), "gray": (130, 130, 135), "sand": (235, 205, 140),
    "skin": (250, 210, 170),
}


def wobble(points: list[tuple[float, float]], amp: float = 3.0) -> list[tuple[float, float]]:
    return [(x + rng.uniform(-amp, amp), y + rng.uniform(-amp, amp)) for x, y in points]


def crayon_line(d: ImageDraw.ImageDraw, pts: list[tuple[float, float]], color: str, width: int = 8) -> None:
    for _ in range(2):
        d.line(wobble(pts, 2.5), fill=COL[color], width=width, joint="curve")


def crayon_fill(d: ImageDraw.ImageDraw, box: tuple[float, float, float, float], color: str, shape: str = "rect") -> None:
    x0, y0, x1, y1 = box
    if shape == "ellipse":
        d.ellipse(box, fill=COL[color])
    else:
        d.polygon(wobble([(x0, y0), (x1, y0), (x1, y1), (x0, y1)], 2), fill=COL[color])
    for y in range(int(y0), int(y1), 9):  # 크레용 결
        d.line([(x0 + 4, y + rng.uniform(-2, 2)), (x1 - 4, y + rng.uniform(-2, 2))], fill=tuple(max(0, c - 18) for c in COL[color]), width=2)


def stick_person(d: ImageDraw.ImageDraw, x: float, y: float, s: float = 1.0, shirt: str = "red") -> None:
    d.ellipse((x - 18 * s, y - 60 * s, x + 18 * s, y - 24 * s), fill=COL["skin"], outline=COL["black"], width=4)
    crayon_line(d, [(x, y - 24 * s), (x, y + 30 * s)], shirt, int(10 * s))
    crayon_line(d, [(x - 28 * s, y - 5 * s), (x + 28 * s, y - 5 * s)], "black", 5)
    crayon_line(d, [(x, y + 30 * s), (x - 18 * s, y + 70 * s)], "black", 5)
    crayon_line(d, [(x, y + 30 * s), (x + 18 * s, y + 70 * s)], "black", 5)
    d.arc((x - 9 * s, y - 48 * s, x + 9 * s, y - 32 * s), 20, 160, fill=COL["black"], width=3)


def sun(d: ImageDraw.ImageDraw, x: float, y: float, r: float = 50) -> None:
    d.ellipse((x - r, y - r, x + r, y + r), fill=COL["yellow"])
    for i in range(10):
        a = i * math.pi / 5
        crayon_line(d, [(x + math.cos(a) * (r + 10), y + math.sin(a) * (r + 10)),
                        (x + math.cos(a) * (r + 40), y + math.sin(a) * (r + 40))], "orange", 6)


def star(d: ImageDraw.ImageDraw, x: float, y: float, r: float = 14) -> None:
    pts = []
    for i in range(10):
        rad = r if i % 2 == 0 else r / 2.3
        a = -math.pi / 2 + i * math.pi / 5
        pts.append((x + math.cos(a) * rad, y + math.sin(a) * rad))
    d.polygon(pts, fill=COL["yellow"])


def new_canvas(bg: str = "white") -> tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGB", (W, H), COL[bg])
    return img, ImageDraw.Draw(img)


def family_beach():
    img, d = new_canvas()
    crayon_fill(d, (0, 0, W, 230), "sky")
    sun(d, 660, 100)
    crayon_fill(d, (0, 380, W, H), "sea")
    crayon_fill(d, (0, 330, W, 390), "sand")
    for i, (x, c) in enumerate([(200, "red"), (280, "purple"), (360, "orange"), (430, "green")]):
        stick_person(d, x, 300 + (i % 2) * 10, 0.9 if i < 2 else 0.7, c)
    for x in range(80, W, 140):
        d.arc((x, 430, x + 80, 470), 200, 340, fill=COL["white"], width=5)
    return img


def house():
    img, d = new_canvas()
    sun(d, 120, 100, 45)
    crayon_fill(d, (0, 470, W, H), "green")
    crayon_fill(d, (250, 270, 550, 470), "orange")
    d.polygon(wobble([(220, 280), (400, 130), (580, 280)], 3), fill=COL["red"])
    crayon_fill(d, (370, 370, 430, 470), "brown")
    crayon_fill(d, (280, 300, 340, 350), "sky")
    crayon_fill(d, (460, 300, 520, 350), "sky")
    return img


def tree_swing():
    img, d = new_canvas()
    crayon_fill(d, (0, 480, W, H), "green")
    crayon_fill(d, (360, 230, 430, 490), "brown")
    d.ellipse((220, 60, 580, 300), fill=COL["dgreen"])
    for _ in range(6):
        x, y = rng.randint(260, 540), rng.randint(90, 260)
        d.ellipse((x - 12, y - 12, x + 12, y + 12), fill=COL["red"])
    crayon_line(d, [(470, 270), (470, 420)], "black", 4)
    crayon_line(d, [(540, 270), (540, 420)], "black", 4)
    crayon_fill(d, (455, 415, 555, 432), "brown")
    return img


def night_stars():
    img, d = new_canvas("navy")
    d.ellipse((580, 60, 680, 160), fill=COL["yellow"])
    d.ellipse((610, 50, 710, 150), fill=COL["navy"])
    for _ in range(16):
        star(d, rng.randint(40, 540), rng.randint(30, 260), rng.randint(9, 16))
    crayon_fill(d, (0, 470, W, H), "dgreen")
    crayon_fill(d, (300, 380, 420, 480), "gray")
    d.polygon([(285, 385), (360, 320), (435, 385)], fill=COL["brown"])
    crayon_fill(d, (340, 410, 375, 445), "yellow")
    return img


def cat():
    img, d = new_canvas()
    d.ellipse((230, 150, 570, 470), fill=COL["orange"])
    d.polygon(wobble([(260, 220), (290, 90), (360, 170)]), fill=COL["orange"])
    d.polygon(wobble([(540, 220), (510, 90), (440, 170)]), fill=COL["orange"])
    d.ellipse((320, 260, 360, 300), fill=COL["black"])
    d.ellipse((440, 260, 480, 300), fill=COL["black"])
    d.polygon([(385, 330), (415, 330), (400, 350)], fill=COL["pink"])
    for dy in (-15, 0, 15):
        crayon_line(d, [(370, 350 + dy), (230, 335 + dy * 2)], "black", 3)
        crayon_line(d, [(430, 350 + dy), (570, 335 + dy * 2)], "black", 3)
    return img


def car():
    img, d = new_canvas()
    crayon_fill(d, (0, 430, W, H), "gray")
    for x in range(40, W, 160):
        crayon_fill(d, (x, 505, x + 80, 518), "white")
    crayon_fill(d, (180, 280, 620, 420), "red")
    d.polygon(wobble([(260, 280), (320, 190), (500, 190), (560, 280)]), fill=COL["red"])
    crayon_fill(d, (330, 205, 400, 270), "sky")
    crayon_fill(d, (420, 205, 495, 270), "sky")
    for x in (270, 530):
        d.ellipse((x - 45, 380, x + 45, 470), fill=COL["black"])
        d.ellipse((x - 18, 407, x + 18, 443), fill=COL["gray"])
    return img


def fish_sea():
    img, d = new_canvas("sea")
    crayon_fill(d, (0, 520, W, H), "sand")
    for x in (120, 680):
        crayon_line(d, [(x, 520), (x + 15, 440), (x - 10, 380), (x + 10, 320)], "green", 10)
    d.ellipse((280, 220, 520, 360), fill=COL["orange"])
    d.polygon(wobble([(520, 290), (600, 220), (600, 360)]), fill=COL["orange"])
    d.ellipse((320, 260, 345, 285), fill=COL["black"])
    for i in range(6):
        r = rng.randint(8, 16)
        x, y = 250 - i * 12, 200 - i * 30
        d.ellipse((x - r, y - r, x + r, y + r), outline=COL["white"], width=3)
    return img


def snowman():
    img, d = new_canvas("sky")
    crayon_fill(d, (0, 470, W, H), "white")
    d.ellipse((290, 300, 510, 520), fill=COL["white"], outline=COL["gray"], width=3)
    d.ellipse((320, 150, 480, 310), fill=COL["white"], outline=COL["gray"], width=3)
    d.ellipse((370, 205, 385, 220), fill=COL["black"])
    d.ellipse((415, 205, 430, 220), fill=COL["black"])
    d.polygon([(398, 232), (455, 245), (398, 250)], fill=COL["orange"])
    crayon_line(d, [(300, 380), (210, 320)], "brown", 7)
    crayon_line(d, [(500, 380), (590, 320)], "brown", 7)
    crayon_fill(d, (335, 110, 465, 160), "red")
    for _ in range(50):
        x, y = rng.randint(0, W), rng.randint(0, 460)
        d.ellipse((x - 5, y - 5, x + 5, y + 5), fill=COL["white"])
    return img


def birthday_cake():
    img, d = new_canvas()
    crayon_fill(d, (220, 300, 580, 480), "pink")
    crayon_fill(d, (220, 280, 580, 315), "white")
    for i, x in enumerate(range(280, 560, 60)):
        crayon_fill(d, (x, 200, x + 18, 285), ["yellow", "sky", "green", "purple", "orange"][i % 5])
        d.ellipse((x - 2, 165, x + 20, 205), fill=COL["orange"])
    for _ in range(12):
        x, y = rng.randint(240, 560), rng.randint(330, 460)
        d.ellipse((x - 8, y - 8, x + 8, y + 8), fill=COL["red"])
    for _ in range(20):
        x, y = rng.randint(20, 780), rng.randint(20, 150)
        d.rectangle((x, y, x + 10, y + 10), fill=COL[rng.choice(["red", "yellow", "blue", "green", "pink"])])
    return img


def rainbow():
    img, d = new_canvas("sky")
    colors = ["red", "orange", "yellow", "green", "blue", "purple"]
    for i, c in enumerate(colors):
        r = 330 - i * 32
        d.arc((400 - r, 480 - r, 400 + r, 480 + r), 180, 360, fill=COL[c], width=30)
    crayon_fill(d, (0, 470, W, H), "green")
    for x in (120, 650):
        d.ellipse((x - 60, 60, x + 60, 120), fill=COL["white"])
        d.ellipse((x - 20, 40, x + 90, 110), fill=COL["white"])
    return img


def rocket():
    img, d = new_canvas("navy")
    for _ in range(25):
        star(d, rng.randint(20, 780), rng.randint(20, 580), rng.randint(6, 12))
    crayon_fill(d, (350, 160, 450, 420), "white")
    d.polygon([(350, 165), (400, 70), (450, 165)], fill=COL["red"])
    d.polygon([(350, 360), (300, 440), (350, 420)], fill=COL["red"])
    d.polygon([(450, 360), (500, 440), (450, 420)], fill=COL["red"])
    d.ellipse((375, 220, 425, 270), fill=COL["sky"])
    d.polygon(wobble([(365, 425), (400, 540), (435, 425)]), fill=COL["orange"])
    d.ellipse((620, 420, 720, 520), fill=COL["purple"])
    return img


def flowers_picnic():
    img, d = new_canvas("sky")
    sun(d, 680, 90, 40)
    crayon_fill(d, (0, 360, W, H), "green")
    for x in range(70, W, 110):
        crayon_line(d, [(x, 560), (x + 5, 430)], "dgreen", 6)
        for a in range(5):
            ang = a * 2 * math.pi / 5
            cx, cy = x + 5 + math.cos(ang) * 22, 420 + math.sin(ang) * 22
            d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=COL[rng.choice(["pink", "red", "purple", "orange"])])
        d.ellipse((x - 7, 413, x + 17, 437), fill=COL["yellow"])
    crayon_fill(d, (280, 300, 520, 360), "red")
    for x in range(280, 520, 40):
        crayon_fill(d, (x, 300, x + 20, 360), "white")
    return img


# (파일명, 그리기 함수, 대상, 장면(아이가 말하는 정답), 정답으로 인정할 핵심어, 아이가 줄 힌트 순서)
DRAWINGS = [
    ("family_beach", family_beach, "가족", "가족이랑 바다에서 물놀이하는 모습", ["물놀이"], ["가족이 뭘 하는지 맞혀 봐!"]),
    ("house", house, "집", "우리 집", ["집"], ["우리 가족이 사는 곳이야"]),
    ("tree_swing", tree_swing, "나무", "사과나무에 매단 그네", ["나무", "그네"], ["나무에 뭐가 매달려 있게?"]),
    ("night_stars", night_stars, "밤하늘", "밤하늘에 별이 가득한 우리 동네", ["밤하늘", "별"], ["밤에 하늘을 봤어"]),
    ("cat", cat, "고양이", "우리 집 고양이", ["고양이"], ["동물이야!"]),
    ("car", car, "자동차", "아빠 차 타고 놀러 가기", ["자동차", "차"], ["타는 거야"]),
    ("fish_sea", fish_sea, "물고기", "바닷속 물고기", ["물고기"], ["물속에 사는 동물이야"]),
    ("snowman", snowman, "눈사람", "눈 오는 날 눈사람 만들기", ["눈사람"], ["겨울에 만드는 거야"]),
    ("birthday_cake", birthday_cake, "케이크", "내 생일 파티 케이크", ["케이크", "생일"], ["먹는 거야, 생일에!"]),
    ("rainbow", rainbow, "무지개", "비 그친 뒤 무지개", ["무지개"], ["비 온 다음에 떠"]),
    ("rocket", rocket, "로켓", "우주로 여행 가는 로켓(상상 이야기)", ["로켓", "우주선"], ["하늘 높이 날아가는 거야"]),
    ("flowers_picnic", flowers_picnic, "꽃밭", "꽃밭으로 소풍 가는 날", ["소풍", "꽃밭"], ["가족이랑 뭐 하는지 맞혀 봐"]),
]


def main() -> int:
    """그림과 메타데이터를 저장합니다."""
    try:
        OUT.mkdir(parents=True, exist_ok=True)
        meta = []
        for name, fn, obj, scene, accept, hints in DRAWINGS:
            img = fn().filter(ImageFilter.SMOOTH)
            path = OUT / f"{name}.png"
            img.save(path, format="PNG", optimize=True)
            meta.append({"file": path.name, "answer_object": obj, "answer_scene": scene,
                         "accept_keywords": accept, "hints": hints,
                         "source": "자체 제작 — Pillow 코드로 생성(scripts/make_sample_drawings.py, 2026-12-01)",
                         "license": "프로젝트 자체 저작물"})
        (OUT / "drawings.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
        logger.info("예시 그림 %d장 생성 → %s", len(meta), OUT)
        return 0
    except Exception:
        logger.exception("그림 생성 실패")
        return 1


if __name__ == "__main__":
    sys.exit(main())
