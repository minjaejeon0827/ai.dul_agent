"""비동기 작업(Job) — 커맨드 패턴 + 작업 실행 전략.

멀티유저 요청 처리 원칙:
    - API 는 무거운 작업(카드 이미지 렌더링, 평가 실행, 인덱스 재생성)을 **즉시 202(처리 중)** 로 접수하고,
      작업 큐에서 처리한 뒤 사용자가 상태를 조회·결과를 다운로드합니다.
    - Redis + Celery 워커가 있으면 Celery 로, 없으면 FastAPI BackgroundTasks 로 실행합니다(전략 패턴).

디자인 패턴:
    - 커맨드(Command): 각 작업을 ``JobCommand`` 객체로 캡슐화해 즉시/지연/원격(Celery) 실행을 같은 방식으로 다룹니다.
    - 전략(Strategy): ``JobRunner`` 구현(Celery / BackgroundTasks)을 설정으로 교체합니다.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
import uuid
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any

from fastapi import BackgroundTasks
from PIL import Image, ImageDraw, ImageFont

from app.core.config import Settings
from app.db.store import DataStore

logger = logging.getLogger(__name__)


class JobCommand(ABC):
    """작업 커맨드."""

    job_type: str = "base"

    def __init__(self, job_id: str, params: dict[str, Any], settings: Settings) -> None:
        self.job_id = job_id
        self.params = params
        self.settings = settings

    @abstractmethod
    def execute(self, store: DataStore, progress: Any) -> Path:
        """작업을 실행하고 결과 파일 경로를 반환합니다."""


def _font(settings: Settings, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    """한글 폰트를 엽니다. Noto CJK TTC 는 1번 글꼴이 한국어(KR)입니다."""
    for index in (1, 0):
        try:
            return ImageFont.truetype(settings.font_path, size=size, index=index)
        except OSError:
            continue
    logger.warning("한글 폰트를 찾지 못함 — 기본 폰트 사용")
    return ImageFont.load_default()


def wrap_pixels(text: str, font: ImageFont.FreeTypeFont | ImageFont.ImageFont, max_width: int) -> list[str]:
    """픽셀 너비 기준 줄바꿈. 한국어는 어절(띄어쓰기) 단위로 끊고, 한 어절이 너무 길 때만 글자 단위로 자릅니다."""
    lines: list[str] = []
    try:
        for paragraph in text.split("\n"):
            current = ""
            for word in paragraph.split(" "):
                candidate = f"{current} {word}".strip()
                if font.getlength(candidate) <= max_width:
                    current = candidate
                    continue
                if current:
                    lines.append(current)
                current = ""
                for ch in word:  # 아주 긴 어절
                    if font.getlength(current + ch) > max_width and current:
                        lines.append(current)
                        current = ""
                    current += ch
            lines.append(current)
        return lines
    finally:
        logger.debug("줄바꿈 %s줄", len(lines))


INK, PAPER, SHEET, CRAYON, SOFT = (31, 43, 77), (242, 245, 243), (255, 255, 255), (255, 197, 49), (74, 86, 117)


class RenderCardJob(JobCommand):
    """추천 결과를 공유용 카드 PNG(1080x1350)로 렌더링합니다. 문장은 저장 원문 그대로, 화면의 책갈피 디자인과 같은 색."""

    job_type = "render_card"

    def execute(self, store: DataStore, progress: Any) -> Path:
        from app.services.quote_service import load_quotes

        rec = store.get_recommendation(self.params["recommendation_id"])
        if not rec or rec.get("status") != "ok":
            raise ValueError("카드로 만들 추천 결과가 없습니다.")
        quotes = {q.quote_id: q for q in load_quotes(self.settings.quotes_path)}
        quote = quotes[rec["quote_id"]]
        progress(30)
        width, height = 1080, 1350
        card = Image.new("RGB", (width, height), PAPER)
        draw = ImageDraw.Draw(card)
        # 책갈피: 바깥 잉크 → 안쪽 종이(테두리 4px), 아래쪽 리본 홈
        left, top, right, bottom, notch = 150, 90, width - 150, height - 70, 90
        outer = [(left, top), (right, top), (right, bottom), (width // 2, bottom - notch), (left, bottom)]
        inner = [(left + 4, top + 4), (right - 4, top + 4), (right - 4, bottom - 6),
                 (width // 2, bottom - notch - 5), (left + 4, bottom - 6)]
        draw.polygon(outer, fill=INK)
        draw.polygon(inner, fill=SHEET)
        draw.rectangle((width // 2 - 5, top + 4, width // 2 + 5, top + 64), fill=CRAYON)

        text_left, text_width = left + 70, right - left - 140
        body_font = _font(self.settings, 56)
        body_lines = wrap_pixels(quote.text, body_font, text_width)
        meta_font = _font(self.settings, 32)
        meta_lines = wrap_pixels(f"{quote.author}, 『{quote.work_title}』", meta_font, text_width)
        small = _font(self.settings, 26)
        label = {"self": "자체 번역", "published": "공개 번역"}.get(quote.translation_type, "")
        block_h = len(body_lines) * 84 + 40 + len(meta_lines) * 48 + (44 if label else 0)
        y = max(top + 140, top + (bottom - notch - top - block_h) // 2 - 20)  # 세로 가운데 정렬
        for line in body_lines:
            draw.text((text_left, y), line, font=body_font, fill=INK)
            y += 84
        y += 40
        for line in meta_lines:
            draw.text((text_left, y), line, font=meta_font, fill=SOFT)
            y += 48
        if label:
            draw.text((text_left, y + 6), label, font=small, fill=SOFT)
        draw.text((text_left, top + 90), "오늘의 문장", font=_font(self.settings, 30), fill=SOFT)
        footer = "아이들 에이전트에서 고른 문장이에요."
        draw.text(((width - draw.textlength(footer, font=small)) // 2, height - 52), footer, font=small, fill=SOFT)
        progress(80)
        out_dir = self.settings.reports_dir / "jobs"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{self.job_id}.png"
        card.save(path, format="PNG", optimize=True)
        return path


class EvaluationJob(JobCommand):
    """골든셋 평가 실행(검색·생성·그림 놀이 지표) — 수십 초 걸리는 작업."""

    job_type = "evaluation"

    def execute(self, store: DataStore, progress: Any) -> Path:
        from evaluation.run_eval import run_all

        progress(10)
        report = asyncio.run(run_all(suite=self.params.get("suite", "all"), write=True))
        progress(90)
        out_dir = self.settings.reports_dir / "jobs"
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / f"{self.job_id}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


COMMANDS: dict[str, type[JobCommand]] = {c.job_type: c for c in (RenderCardJob, EvaluationJob)}


def run_command(job_type: str, job_id: str, params: dict[str, Any], settings: Settings, store: DataStore) -> None:
    """커맨드를 실행하고 상태를 갱신합니다(Celery 워커·BackgroundTasks 공통 진입점)."""
    store.update_job(job_id, status="processing", progress=5)
    try:
        command = COMMANDS[job_type](job_id, params, settings)
        path = command.execute(store, lambda p: store.update_job(job_id, progress=int(p)))
        store.update_job(job_id, status="done", progress=100, result_path=str(path))
        logger.info("작업 완료 job=%s type=%s", job_id, job_type)
    except Exception as exc:
        logger.exception("작업 실패 job=%s", job_id)
        store.update_job(job_id, status="failed", error=str(exc)[:300])
    finally:
        logger.debug("작업 종료 처리 job=%s", job_id)


class JobRunner(ABC):
    """작업 실행 전략."""

    name = "base"

    def __init__(self, settings: Settings, store: DataStore) -> None:
        self.settings = settings
        self.store = store

    def submit(self, job_type: str, params: dict[str, Any], created_by: str, background: BackgroundTasks | None) -> str:
        """작업을 접수하고 job_id 를 반환합니다."""
        if job_type not in COMMANDS:
            raise ValueError(f"알 수 없는 작업: {job_type}")
        job_id = "job_" + uuid.uuid4().hex[:16]
        self.store.create_job({"job_id": job_id, "job_type": job_type, "status": "queued", "params": params,
                               "created_by": created_by})
        self._dispatch(job_type, job_id, params, background)
        return job_id

    @abstractmethod
    def _dispatch(self, job_type: str, job_id: str, params: dict[str, Any], background: BackgroundTasks | None) -> None: ...


class BackgroundTaskRunner(JobRunner):
    """FastAPI BackgroundTasks 로 같은 프로세스에서 응답 후 실행."""

    name = "background"

    def _dispatch(self, job_type: str, job_id: str, params: dict[str, Any], background: BackgroundTasks | None) -> None:
        if background is None:
            run_command(job_type, job_id, params, self.settings, self.store)
            return
        background.add_task(run_command, job_type, job_id, params, self.settings, self.store)


class CeleryJobRunner(JobRunner):
    """Redis 브로커 + Celery 워커로 다른 프로세스·컨테이너에서 실행."""

    name = "celery"

    def _dispatch(self, job_type: str, job_id: str, params: dict[str, Any], background: BackgroundTasks | None) -> None:
        from app.tasks.celery_app import run_job_task

        run_job_task.delay(job_type, job_id, params)


class AdaptiveJobRunner(JobRunner):
    """Celery 워커가 있으면 Celery, 없으면 FastAPI BackgroundTasks 로 보내는 실행기.

    예전에는 FastAPI 가 켜질 때 한 번만 워커를 확인해서, 워커를 늦게 켜면 FastAPI 를 다시 시작해야 했습니다.
    이제는 마지막 확인 결과를 기억해 두고(기본 30초), 오래되면 백그라운드 스레드에서 다시 확인합니다.
    「연동 상태」 점검이 워커 수를 알려 주면 그 자리에서 바로 전환합니다.

    디자인 패턴: 전략(Strategy) — 작업마다 두 실행 전략 중 하나를 고릅니다.
    """

    REFRESH_S = 30.0

    def __init__(self, settings: Settings, store: DataStore, workers: int = 0) -> None:
        super().__init__(settings, store)
        self._celery = CeleryJobRunner(settings, store)
        self._background = BackgroundTaskRunner(settings, store)
        self._workers = workers
        self._checked_at = time.monotonic()
        self._lock = threading.Lock()
        self._refreshing = False

    @property
    def name(self) -> str:  # type: ignore[override]
        """지금 쓰는 실행기 이름(celery | background)."""
        return "celery" if self._workers > 0 else "background"

    @property
    def workers(self) -> int:
        """마지막으로 확인한 Celery 워커 수."""
        return self._workers

    def observe_workers(self, count: int) -> bool:
        """워커 수를 알려 줍니다. 실행기가 바뀌면 True."""
        with self._lock:
            before = self.name
            self._workers = max(0, int(count))
            self._checked_at = time.monotonic()
            changed = before != self.name
        if changed:
            logger.info("작업 실행기 전환: %s → %s (워커 %d개)", before, self.name, count)
        return changed

    def _refresh_in_background(self) -> None:
        """확인 결과가 오래됐으면 스레드에서 워커 PING(요청 처리는 막지 않음)."""
        with self._lock:
            if self._refreshing or time.monotonic() - self._checked_at < self.REFRESH_S:
                return
            self._refreshing = True

        def _run() -> None:
            try:
                from app.services.infra_probe import ping_workers

                self.observe_workers(len(ping_workers(1.0)))
            except Exception:  # noqa: BLE001 — 브로커가 꺼져 있으면 워커 0개로 봅니다
                logger.warning("Celery 워커 재확인 실패 — BackgroundTasks 사용")
                self.observe_workers(0)
            finally:
                self._refreshing = False

        threading.Thread(target=_run, name="celery-refresh", daemon=True).start()

    def _dispatch(self, job_type: str, job_id: str, params: dict[str, Any], background: BackgroundTasks | None) -> None:
        self._refresh_in_background()
        runner = self._celery if self._workers > 0 else self._background
        runner._dispatch(job_type, job_id, params, background)


def create_job_runner(settings: Settings, store: DataStore) -> JobRunner:
    """설정·인프라 상태에 맞는 실행기를 고릅니다.

    - JOB_RUNNER=background, 또는 Celery 설정이 없으면: BackgroundTasks 고정
    - Celery 를 쓰도록 설정했고 저장소가 MySQL 이면: AdaptiveJobRunner(워커가 나중에 켜져도 자동 전환)
      (워커가 같은 MySQL 의 jobs 테이블을 갱신하므로 MySQL 이 필요합니다)
    """
    wants_celery = settings.job_runner == "celery" or (settings.job_runner == "auto" and settings.celery_broker_url)
    if wants_celery and store.backend == "mysql":
        workers = 0
        try:
            from app.tasks.celery_app import celery_app

            workers = len(celery_app.control.ping(timeout=1.0) or [])
            logger.info("Celery 워커 %d개 응답", workers)
        except Exception:  # noqa: BLE001 — 브로커가 꺼져 있어도 서버는 떠야 함(워커 0개로 시작)
            logger.warning("Celery 브로커 연결 실패 — 워커가 켜지면 자동으로 Celery 로 전환합니다")
        runner = AdaptiveJobRunner(settings, store, workers)
        logger.info("작업 실행기: %s (자동 전환)", runner.name)
        return runner
    logger.info("작업 실행기: FastAPI BackgroundTasks")
    return BackgroundTaskRunner(settings, store)
