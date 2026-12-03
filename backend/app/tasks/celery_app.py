"""Celery 애플리케이션(Redis 브로커).

실행:
    (리눅스/macOS 전용) celery -A app.tasks.celery_app.celery_app worker --loglevel=INFO --concurrency=2
    (Windows 전용) celery -A app.tasks.celery_app.celery_app worker --loglevel=INFO --pool=threads --concurrency=2

실행 순서:
    1. Docker Desktop 프로그램 실행
    2. Ubuntu 리눅스 터미널 화면에서 아래처럼 Docker로 Redis 실행 명령어 입력 및 엔터
        (처음 실행하는 경우) docker run -d --name aidul-redis -p 6379:6379 redis:7
        (두번째 부터 실행하는 경우) docker start aidul-redis        # 처음이면 위의 docker run 명령
    3. VSCode 터미널 화면 이동 -> cd "D:\\minjae\\aidul-agent\\backend" 폴더 경로 이동
    4. 아래처럼 (Windows 전용) Celery 애플리케이션 실행 명령어 입력 및 엔터
        celery -A app.tasks.celery_app.celery_app worker --loglevel=INFO --pool=threads --concurrency=2
    5. Redis 사용 안할 경우 Ubuntu 리눅스 터미널 화면에서 아래처럼 Docker로 Redis 정지 명령어 입력 및 엔터
        docker stop aidul-redis

워커는 API 와 같은 MySQL 을 공유하므로 작업 상태(jobs 테이블)가 그대로 조회됩니다.
"""

from __future__ import annotations

import logging

from celery import Celery

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_settings = get_settings()

celery_app = Celery(
    "aidul",
    broker=_settings.celery_broker_url or _settings.redis_url or "redis://127.0.0.1:6379/0",
    backend=_settings.celery_result_backend or _settings.celery_broker_url or _settings.redis_url,
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],  # pickle 역직렬화 금지(신뢰할 수 없는 데이터 역직렬화 방지)
    result_serializer="json",
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_time_limit=600,
    timezone="Asia/Seoul",
)


@celery_app.task(name="aidul.run_job", bind=True, max_retries=1)
def run_job_task(self, job_type: str, job_id: str, params: dict) -> str:  # type: ignore[no-untyped-def]
    """Celery 워커에서 커맨드를 실행합니다."""
    from app.db.mysql import MySQLPool
    from app.db.store import MySQLStore
    from app.tasks.jobs import run_command

    try:
        run_command(job_type, job_id, params, _settings, MySQLStore(MySQLPool.instance(_settings)))
        return job_id
    except Exception as exc:  # pragma: no cover - 워커 재시도
        logger.exception("Celery 작업 실패 job=%s", job_id)
        raise self.retry(exc=exc, countdown=5)
