"""오프라인(규칙 기반) LLM 대체 공급자.

목적:
    - OpenAI API 키가 없는 개발·테스트·CI·데모 환경에서도 LangGraph 전체 흐름을 그대로 검증합니다.
    - 결과가 결정적(deterministic)이라 회귀 테스트·평가 기준선(baseline)으로 쓰기 좋습니다.

주의:
    - 응답 품질의 상한은 gpt-6-luna(온라인) 쪽이 훨씬 높습니다. 평가 보고서에서 두 모드를 구분해 보고합니다.
"""

from __future__ import annotations

import logging
import re

from app.llm.base import GuessContext, LLMProvider, SelectionContext
from app.llm.vision_features import DrawingFeatures
from app.rag.tokenizer import KoreanTokenizer
from app.schemas.drawing import LLMGuess
from app.schemas.quotes import MESSAGE_LABELS, TOPIC_LABELS, LLMSelection

logger = logging.getLogger(__name__)


def has_batchim(word: str) -> bool:
    """마지막 글자에 받침이 있는지 확인합니다(조사 선택용)."""
    if not word:
        return False
    code = ord(word[-1]) - 0xAC00
    return 0 <= code <= 11171 and code % 28 != 0


def josa(word: str, pair: tuple[str, str]) -> str:
    """받침 유무에 따라 조사를 붙입니다. pair=(받침 있을 때, 없을 때)."""
    return word + (pair[0] if has_batchim(word) else pair[1])


SCENE_ACTIVITY = {
    "바닷가": "물놀이하는", "밤하늘": "별을 구경하는", "공원": "소풍 가는", "눈 오는 날": "눈사람 만드는",
    "생일 파티": "생일 파티 하는", "무지개": "무지개를 보는", "집": "집에서 노는", "나무": "나무 아래에서 노는",
}
CATEGORY_GUESSES = {
    "동물": {"orange": "고양이", "brown": "강아지", "gray": "코끼리", "green": "개구리", "blue": "물고기", "_": "토끼"},
    "탈것": {"red": "소방차", "yellow": "버스", "blue": "자동차", "gray": "기차", "_": "자동차"},
    "음식": {"red": "딸기", "pink": "케이크", "yellow": "바나나", "brown": "빵", "_": "과일"},
    "날씨": {"white": "눈", "blue": "비", "yellow": "맑은 날", "_": "구름"},
    "사람": {"_": "친구들"},
}
CATEGORY_WORDS = {
    "동물": ("동물", "애완", "반려", "짐승"), "탈것": ("탈것", "차", "타는", "자동차"),
    "음식": ("음식", "먹는", "먹을", "과일", "간식"), "날씨": ("날씨", "계절"), "사람": ("사람", "친구", "누구"),
}
PEOPLE_WORDS = ("가족", "엄마", "아빠", "동생", "형", "누나", "언니", "오빠", "친구", "할머니", "할아버지", "우리")
ACTIVITY_ASK = re.compile(r"(뭘|뭐|무엇을|무얼)\s*하(는지|고)|하는 (거|것)|뭐 해|무슨 놀이|어디 (가|갔)")


class OfflineProvider(LLMProvider):
    """규칙 기반 공급자."""

    name = "offline-rules"

    async def select_quote(self, ctx: SelectionContext) -> LLMSelection:
        """후보 점수·메시지 선호도로 문구를 고릅니다."""
        if ctx.out_of_scope or not ctx.candidates:
            return LLMSelection(selected_quote_id=None, reason="상황에 맞는 문장을 찾지 못했어요.")
        best: tuple[float, dict] | None = None
        for cand in ctx.candidates:
            score = float(cand["retrieval_score"])
            msgs = set(cand["message_codes"])
            score += 0.012 * len(set(cand["topic_codes"]) & set(ctx.topics))
            score += 0.018 * len(msgs & set(ctx.preferred_messages))
            if msgs & set(ctx.discouraged_messages) and not msgs & set(ctx.preferred_messages):
                score -= 0.03
            if cand.get("difficulty") == "medium":
                score -= 0.002
            if best is None or score > best[0]:
                best = (score, cand)
        if best is None:  # 후보가 있으면 일어나지 않지만, assert 대신 명시적으로 처리(-O 실행 시에도 안전)
            raise ValueError("선택할 후보가 없습니다.")
        cand = best[1]
        topic_hit = [t for t in cand["topic_codes"] if t in ctx.topics]
        if not topic_hit and not (set(cand["message_codes"]) & set(ctx.preferred_messages)) and cand["dense"] < 0.12:
            return LLMSelection(selected_quote_id=None, reason="상황에 충분히 맞는 문장이 없어요.")
        msg_hit = [m for m in cand["message_codes"] if m in ctx.preferred_messages] or cand["message_codes"][:1]
        topic_label = TOPIC_LABELS[topic_hit[0]] if topic_hit else "지금 이야기한"
        msg_label = MESSAGE_LABELS[msg_hit[0]]
        reason = f"{topic_label} 고민에 '{msg_label}'의 마음을 전하는 문장이에요. {cand['meaning']}"
        return LLMSelection(selected_quote_id=cand["quote_id"], reason=reason[:150], used_message_tags=msg_hit)

    async def guess_drawing(self, ctx: GuessContext) -> LLMGuess:
        """색·위치 단서와 아이의 힌트로 추측 문장을 만듭니다."""
        feats: DrawingFeatures = ctx.features or DrawingFeatures(clues=["여러 가지 색"], scenes=["재미있는 장면"])
        hint_text = " ".join(ctx.hints)
        clue = feats.clues[0]
        candidates: list[str] = []
        if hint_text:
            candidates.extend(self._from_hint(hint_text, feats))
        for scene in feats.scenes:
            candidates.append(f"{josa(clue, ('이', '가'))} 보이네! {josa(scene, ('을', '를'))} 그린 걸까?")
        for extra in feats.clues[1:]:
            candidates.append(f"{josa(extra, ('도', '도'))} 있네. {extra.split()[-1]} 그림일까?")
        candidates.append("어떤 이야기를 그린 걸까? 힌트를 하나 더 줄래?")
        for text in candidates:
            if text not in ctx.previous_guesses and len(text) <= 60:
                return LLMGuess(guess=text, clues=feats.clues[:3])
        return LLMGuess(guess=f"{ctx.round}번째 생각: 즐거운 하루를 그린 걸까?", clues=feats.clues[:3])

    @staticmethod
    def _from_hint(hint: str, feats: DrawingFeatures) -> list[str]:
        """힌트 문장에서 사람·범주·활동 요청을 읽어 추측 후보를 만듭니다."""
        nouns = KoreanTokenizer.instance().nouns(hint)
        people = next((w for w in PEOPLE_WORDS if w in hint), None)
        clue = feats.clues[0]
        scene = feats.scenes[0]
        out: list[str] = []
        if ACTIVITY_ASK.search(hint) or people:
            subject = people or "친구들"
            activity = SCENE_ACTIVITY.get(scene, "함께 노는")
            out.append(f"{josa(clue, ('이', '가'))} 보이네. {josa(subject, ('이', '가'))} {activity} 모습일까?")
            for other_scene in feats.scenes[1:]:
                act = SCENE_ACTIVITY.get(other_scene)
                if act:
                    out.append(f"그럼 {josa(subject, ('이', '가'))} {act} 모습일까?")
        dominant = max(feats.total, key=lambda c: 0 if c in ("white", "gray", "dark", "sky") else feats.total[c], default="_")
        for category, words in CATEGORY_WORDS.items():
            if any(w in hint for w in words):
                table = CATEGORY_GUESSES[category]
                name = table.get(dominant, table["_"])
                out.append(f"{josa(category, ('이라면', '라면'))}… {name}일까?")
        for noun in nouns:
            if noun not in PEOPLE_WORDS and len(noun) >= 2 and noun not in ("힌트", "정답", "그림"):
                out.append(f"{josa(noun, ('이', '가'))} 나오는 {scene} 그림일까?")
                break
        return out
