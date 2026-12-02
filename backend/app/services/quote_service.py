"""'오늘의 문장' 서비스 — 퍼사드(Facade).

라우터·MCP 서버·평가 스크립트는 이 클래스 하나만 호출하면 됩니다.
내부에서 가드 체인, 하이브리드 검색, LangGraph, 저장소를 조립·호출합니다.

핵심 규칙:
    - 같은 대화(conversation_id)와 같은 요약이면 저장된 결과를 재사용합니다(화면을 다시 열 때마다 재추천 금지).
    - 고민 요약은 PII 마스킹 후 저장하며, 원문은 저장하지 않습니다.
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from pathlib import Path

from app.core.config import Settings
from app.core.errors import ServiceError
from app.db.store import DataStore
from app.graphs.common import EventBus
from app.graphs.quote_graph import SAFETY_RESOURCES, QuoteGraphBuilder
from app.rag.topic_classifier import load_topic_classifier
from app.guards.factory import GuardFactory
from app.llm.base import LLMProvider
from app.rag.embeddings import EmbeddingStrategy
from app.rag.retriever import QuoteIndexBuilder
from app.schemas.quotes import (MESSAGE_LABELS, TOPIC_LABELS, Quote, QuoteOut, RecommendRequest,
                                RecommendResponse, ReportPreview, SafetyNotice)

logger = logging.getLogger(__name__)


def load_quotes(path: Path) -> list[Quote]:
    """JSON 데이터 파일에서 문구를 읽고 스키마 검증합니다.

    Raises:
        ServiceError: 파일이 없거나 형식이 잘못된 경우.
    """
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        quotes = [Quote.model_validate(item) for item in raw]
        logger.info("문구 데이터 로드 %d건 (servable=%d)", len(quotes), sum(q.servable for q in quotes))
        return quotes
    except FileNotFoundError as exc:
        raise ServiceError(500, "QUOTES_MISSING", "문구 데이터 파일이 없습니다.") from exc
    except Exception as exc:
        logger.exception("문구 데이터 검증 실패")
        raise ServiceError(500, "QUOTES_INVALID", "문구 데이터 형식이 올바르지 않습니다.") from exc


def to_quote_out(quote: Quote) -> QuoteOut:
    """저장 원문 그대로 응답 모델을 만듭니다(번역 여부를 명시)."""
    source = f"{quote.author}, 「{quote.work_title}」"
    if quote.source_detail:
        source += f" · {quote.source_detail}"
    return QuoteOut(quote_id=quote.quote_id, text=quote.text, author=quote.author, work_title=quote.work_title,
                    source_type=quote.source_type, source=source, source_url=quote.source_url,
                    translator=quote.translator, translation_type=quote.translation_type,
                    original_text=quote.original_text)


class QuoteService:
    """오늘의 문장 퍼사드."""

    def __init__(self, settings: Settings, store: DataStore, llm: LLMProvider, embedder: EmbeddingStrategy,
                 guards: GuardFactory, events: EventBus) -> None:
        self.settings = settings
        self.store = store
        self.llm = llm
        self.embedder = embedder
        all_quotes = load_quotes(settings.quotes_path)
        self.quotes: dict[str, Quote] = {q.quote_id: q for q in all_quotes}
        try:
            store.sync_quotes(all_quotes)
        except Exception:
            logger.exception("문구 DB 동기화 실패 — 검색은 파일 데이터로 계속")
        retriever = QuoteIndexBuilder(settings, embedder).with_quotes(all_quotes).load_or_embed().build()
        self.retriever = retriever
        self.topic_classifier = load_topic_classifier(settings.topic_classifier_path)
        self.graph = QuoteGraphBuilder(guards.quote_input_chain(), retriever, self.quotes, llm, events,
                                       settings.retrieval_top_k, settings.candidate_k,
                                       topic_classifier=self.topic_classifier).build()

    @property
    def engine_info(self) -> dict[str, str]:
        """응답에 표시할 엔진 정보."""
        return {"llm": self.llm.name, "embedding": self.embedder.name, "retrieval": "faiss+bm25(kiwi)+rrf"}

    async def recommend(self, req: RecommendRequest, request_id: str) -> RecommendResponse:
        """문구를 추천합니다.

        Args:
            req: 추천 요청.
            request_id: 추적 ID.

        Returns:
            RecommendResponse.
        """
        start = time.perf_counter()
        state: dict = {}
        try:
            masked_for_hash, _ = await self._mask(req.summary)
            summary_hash = hashlib.sha256(masked_for_hash.encode()).hexdigest()
            if req.conversation_id:
                await self.store.arun("ensure_conversation", req.conversation_id)
                if not req.force_new:
                    cached = await self.store.arun("find_recommendation", req.conversation_id, summary_hash)
                    if cached:
                        return self._from_record(cached, request_id, reused=True)
            state = await self.graph.ainvoke({
                "request_id": request_id, "raw_summary": req.summary, "recent_ids": req.recent_quote_ids,
                "topic_tags": req.topic_tags, "attempts": 0, "trace": [],
            })
            latency = int((time.perf_counter() - start) * 1000)
            rec_id = "rec_" + uuid.uuid4().hex[:16]
            record = {
                "recommendation_id": rec_id, "conversation_id": req.conversation_id, "summary_hash": summary_hash,
                "masked_summary": state.get("summary", masked_for_hash)[:1000], "quote_id": state.get("quote_id"),
                "status": state.get("status", "no_result"), "reason": state.get("reason"),
                "matched_topics": state.get("matched_topics", []), "matched_messages": state.get("matched_messages", []),
                "engine": state.get("engine", self.llm.name), "latency_ms": latency,
                "safety": bool(state.get("safety")), "block_code": state.get("block_code"),
            }
            await self.store.arun("save_recommendation", record)
            return self._from_record(record, request_id)
        except ServiceError:
            raise
        except Exception as exc:
            logger.exception("추천 처리 실패")
            raise ServiceError(503, "RECOMMEND_FAILED", "추천을 만들지 못했어요. 잠시 후 다시 시도해 주세요.") from exc
        finally:
            logger.info("추천 처리 status=%s nodes=%d", state.get("status"), len(state.get("trace", [])))

    async def _mask(self, text: str) -> tuple[str, list[str]]:
        """해시·저장용으로 PII 를 먼저 마스킹합니다."""
        from app.guards.input_validation import sanitize_text

        return self._pii.mask(sanitize_text(text))

    @property
    def _pii(self):  # type: ignore[no-untyped-def]
        from app.guards.pii import PIIGuard

        if not hasattr(self, "_pii_guard"):
            self._pii_guard = PIIGuard()
        return self._pii_guard

    def _from_record(self, rec: dict, request_id: str, reused: bool = False) -> RecommendResponse:
        """저장 레코드를 응답 모델로 변환합니다(카드·리포트가 같은 결과를 재사용)."""
        quote = self.quotes.get(rec["quote_id"]) if rec.get("quote_id") else None
        safety = None
        if rec.get("safety") or (rec.get("status") == "no_result" and str(rec.get("block_code", "")).startswith("CRISIS")):
            safety = SafetyNotice(message="혼자 견디지 않아도 돼요. 지금 바로 이야기를 들어 줄 곳이 있어요.",
                                  resources=SAFETY_RESOURCES)
        status = rec["status"]
        return RecommendResponse(
            request_id=request_id, recommendation_id=rec["recommendation_id"], status=status,
            quote=to_quote_out(quote) if quote and status == "ok" else None,
            reason=rec.get("reason"), matched_topics=[TOPIC_LABELS.get(t, t) for t in rec.get("matched_topics", [])],
            matched_messages=[MESSAGE_LABELS.get(m, m) for m in rec.get("matched_messages", [])],
            safety_notice=safety, block_code=rec.get("block_code") if status == "blocked" else None,
            engine={**self.engine_info, "llm": rec.get("engine", self.llm.name)}, reused=reused,
            latency_ms=int(rec.get("latency_ms", 0)),
        )

    async def get_recommendation(self, recommendation_id: str, request_id: str) -> RecommendResponse:
        """저장된 추천을 조회합니다(재추천 없음)."""
        rec = await self.store.arun("get_recommendation", recommendation_id)
        if not rec:
            raise ServiceError(404, "NOT_FOUND", "추천 결과를 찾을 수 없어요.")
        return self._from_record(rec, request_id, reused=True)

    async def create_report(self, recommendation_id: str, request_id: str) -> ReportPreview:
        """추천 결과를 리포트에 연결합니다(실제 리포트 생성은 후속 작업 — 여기서는 미리보기)."""
        rec = await self.get_recommendation(recommendation_id, request_id)
        if rec.status != "ok":
            raise ServiceError(409, "NO_QUOTE", "추천된 문장이 있는 결과만 리포트에 담을 수 있어요.")
        report_id = "rep_" + uuid.uuid4().hex[:16]
        raw = await self.store.arun("get_recommendation", recommendation_id)
        await self.store.arun("save_report", {"report_id": report_id, "conversation_id": raw.get("conversation_id"),
                                              "recommendation_id": recommendation_id, "title": "오늘의 마음 리포트"})
        return await self.get_report(report_id, request_id)

    async def get_report(self, report_id: str, request_id: str) -> ReportPreview:
        """리포트 미리보기."""
        report = await self.store.arun("get_report", report_id)
        if not report:
            raise ServiceError(404, "NOT_FOUND", "리포트를 찾을 수 없어요.")
        rec = await self.get_recommendation(report["recommendation_id"], request_id)
        return ReportPreview(report_id=report_id, title=report["title"], created_at=str(report["created_at"]),
                             recommendation=rec)

    def get_quote(self, quote_id: str) -> QuoteOut:
        """문구 단건 조회(서비스 가능 문구만)."""
        quote = self.quotes.get(quote_id)
        if not quote or not quote.servable:
            raise ServiceError(404, "NOT_FOUND", "문구를 찾을 수 없어요.")
        return to_quote_out(quote)

    def search(self, keyword: str | None, topic: str | None, limit: int = 10) -> list[dict]:
        """키워드·주제로 문구 목록을 찾습니다(관리·MCP 용, 추천 아님)."""
        out: list[dict] = []
        for quote in self.quotes.values():
            if not quote.servable:
                continue
            if topic and topic not in quote.topic_tags:
                continue
            if keyword and keyword not in quote.text and keyword not in quote.meaning:
                continue
            out.append({"quote_id": quote.quote_id, "text": quote.text, "author": quote.author,
                        "work_title": quote.work_title, "topics": [TOPIC_LABELS[t] for t in quote.topic_tags],
                        "messages": [MESSAGE_LABELS[m] for m in quote.message_tags]})
            if len(out) >= limit:
                break
        return out
