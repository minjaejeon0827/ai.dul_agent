"""주제 분류기 학습 데이터(합성) 생성.

- 6개 주제 × 상황 구문 20개를 '상황 구문 단위'로 학습 15 / 테스트 5 로 나눕니다.
  같은 구문의 변형이 학습·테스트에 섞이지 않게 해서 일반화 성능을 정직하게 잽니다.
- 외부 검증: 골든셋 요약(사람이 쓴 문장, 36건)으로 한 번 더 확인합니다.
"""

from __future__ import annotations

import itertools
import json
import logging
import random
from pathlib import Path

logger = logging.getLogger(__name__)

TOPICS = ["STUDY", "CAREER", "FRIEND", "FAMILY", "SELF", "EMOTION"]

PHRASES: dict[str, list[str]] = {
    "STUDY": ["시험 성적이 떨어졌다", "수행평가가 밀려 있다", "공부 계획을 못 지켰다", "수학 문제가 안 풀린다",
              "모의고사를 망쳤다", "숙제가 너무 많다", "학원 숙제를 못 했다", "공부해도 성적이 안 오른다",
              "수업 시간에 집중이 안 된다", "발표 준비가 막막하다", "영어 단어가 안 외워진다", "중간고사가 다가온다",
              "시험 범위를 다 못 봤다", "성적표를 받았다", "실험 보고서가 어렵다", "기말고사 공부를 미루고 있다",
              "선생님께 질문하기가 창피하다", "문제집을 끝까지 못 풀었다", "점수가 기대보다 낮게 나왔다", "공부 방법을 모르겠다"],
    "CAREER": ["꿈이 없어서 막막하다", "진로를 정하지 못했다", "하고 싶은 일이 없다", "고등학교 선택이 고민이다",
               "장래 희망을 써 내야 한다", "좋아하는 일이 직업이 될지 모르겠다", "친구들은 다 꿈이 있는 것 같다",
               "미래가 걱정된다", "어떤 학과에 갈지 모르겠다", "특성화고와 일반고 사이에서 고민한다", "직업 체험을 다녀왔다",
               "나중에 뭐가 될지 모르겠다", "진로 상담을 받고 싶다", "내 재능이 뭔지 모르겠다", "꿈을 바꿔도 되는지 궁금하다",
               "원하는 대학이 너무 멀게 느껴진다", "진로 검사 결과가 마음에 안 든다", "하고 싶은 게 너무 많아 고르지 못한다",
               "진로 준비가 남들보다 늦은 것 같다", "꿈을 말하기가 부끄럽다"],
    "FRIEND": ["친구랑 싸웠다", "단톡방에서 소외된 느낌이다", "친한 친구가 다른 애랑 더 친해졌다", "새 반에 친구가 없다",
               "친구가 내 비밀을 말했다", "친구에게 서운한 말을 들었다", "점심을 혼자 먹는다", "친구 사이에서 눈치를 본다",
               "친구가 전학을 갔다", "친구에게 사과하고 싶다", "모둠 활동에서 끼지 못했다", "친구들이 내 말을 무시한다",
               "친구랑 연락이 끊겼다", "친구 생일에 초대받지 못했다", "친구의 부탁을 거절하기 어렵다", "친구가 나를 오해했다",
               "새 친구를 사귀고 싶다", "친구 관계가 피곤하다", "친구에게 질투가 난다", "친구와 화해하고 싶다"],
    "FAMILY": ["엄마랑 말다툼했다", "부모님이 성적 얘기만 한다", "동생과 자주 싸운다", "부모님이 내 마음을 몰라준다",
               "아빠와 대화가 없다", "부모님이 자꾸 비교한다", "집에서 잔소리를 듣는다", "형이 내 물건을 마음대로 쓴다",
               "부모님이 진로를 정해 준다", "할머니가 보고 싶다", "부모님이 바빠서 얼굴을 못 본다", "가족 여행이 취소됐다",
               "부모님이 싸우는 소리를 들었다", "이사를 가게 되었다", "부모님께 혼났다", "용돈 문제로 가족과 다퉜다",
               "가족에게 고맙다는 말을 못 했다", "부모님이 동생만 챙긴다", "휴대폰 사용 시간으로 부모님과 다퉜다",
               "집에 가면 마음이 무겁다"],
    "SELF": ["내 외모가 마음에 안 든다", "키가 작아서 신경 쓰인다", "나는 잘하는 게 없는 것 같다", "다른 사람과 자꾸 비교한다",
             "SNS를 보면 내가 초라해 보인다", "자신감이 없다", "내 성격이 싫다", "나를 잘 모르겠다",
             "사람들 앞에서 말하기가 떨린다", "실수할까 봐 아무것도 못 한다", "남의 시선이 신경 쓰인다", "내 장점을 찾고 싶다",
             "나만 뒤처진 느낌이다", "칭찬을 들어도 믿기지 않는다", "내 목소리가 싫다", "거울을 보기 싫다",
             "나다운 게 뭔지 모르겠다", "내가 부족하다고 느낀다", "완벽해야 할 것 같다", "나를 좋아하고 싶다"],
    "EMOTION": ["이유 없이 짜증이 난다", "요즘 너무 지친다", "마음이 답답하다", "아무것도 하기 싫다", "자꾸 눈물이 난다",
                "불안해서 잠이 안 온다", "기분이 오락가락한다", "쉬면 죄책감이 든다", "화가 자꾸 난다", "외롭다고 느낀다",
                "마음이 텅 빈 것 같다", "걱정이 너무 많다", "우울한 기분이 계속된다", "사소한 일에도 예민해진다",
                "의욕이 생기지 않는다", "마음이 지쳐 있다", "슬픈 일이 있었다", "긴장이 풀리지 않는다",
                "감정을 표현하기 어렵다", "기운이 없다"],
}
PREFIXES = ["", "요즘 ", "오늘 ", "며칠째 ", "사실 "]
ENDINGS = ["고 함.", "는 얘기를 함.", "면서 위로받고 싶다고 함.", "고 하면서 조언을 원함.", "며 속상해함.",
           "고 털어놓음.", "는 고민을 이야기함."]


def build_splits(seed: int = 42, test_per_topic: int = 5) -> dict[str, list[tuple[str, int]]]:
    """구문 단위로 학습/테스트를 나눈 (문장, 라벨) 목록을 만듭니다."""
    rng = random.Random(seed)
    train: list[tuple[str, int]] = []
    test: list[tuple[str, int]] = []
    try:
        for label, topic in enumerate(TOPICS):
            phrases = PHRASES[topic][:]
            rng.shuffle(phrases)
            for i, phrase in enumerate(phrases):
                target = test if i < test_per_topic else train
                for prefix, ending in itertools.product(PREFIXES, ENDINGS):
                    target.append((f"{prefix}{phrase}{ending}", label))
        rng.shuffle(train)
        return {"train": train, "test": test}
    finally:
        logger.info("합성 데이터 train=%s test=%s", len(train), len(test))


def quote_label_examples(path: Path) -> list[tuple[str, int]]:
    """문구 데이터의 '적합한 상황'·'의미' 설명(사람 검토 라벨)을 주제별 학습 문장으로 추가합니다."""
    out: list[tuple[str, int]] = []
    try:
        for q in json.loads(path.read_text(encoding="utf-8")):
            if not q.get("servable", True):
                continue
            texts = list(q.get("suitable_situations") or []) + [q.get("meaning") or ""]
            for topic in q.get("topic_tags", []):
                if topic in TOPICS:
                    out.extend((t, TOPICS.index(topic)) for t in texts if t)
        return out
    except Exception:
        logger.exception("문구 라벨 읽기 실패")
        return []
    finally:
        logger.info("문구 라벨 기반 학습 문장 %s건", len(out))


def golden_examples(path: Path) -> list[tuple[str, list[int]]]:
    """골든셋 요약과 기대 주제(복수 정답)를 읽습니다(주제가 없는 케이스는 제외)."""
    try:
        cases = json.loads(path.read_text(encoding="utf-8"))
        out = []
        for c in cases:
            labels = [TOPICS.index(t) for t in c.get("expected_topics", []) if t in TOPICS]
            if labels:
                out.append((c["summary"], labels))
        return out
    except Exception:
        logger.exception("골든셋 읽기 실패")
        return []
