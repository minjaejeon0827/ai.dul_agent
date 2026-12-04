"""작업 실행기 자동 전환: 워커가 FastAPI 보다 늦게 켜져도 재시작 없이 Celery 로."""

from __future__ import annotations

from types import SimpleNamespace

from app.tasks import jobs as jobs_module
from app.tasks.jobs import AdaptiveJobRunner, BackgroundTaskRunner, create_job_runner
from tests.conftest import make_settings


class _Store:
    backend = "mysql"

    def __init__(self) -> None:
        self.jobs: dict[str, dict] = {}

    def create_job(self, job: dict) -> None:
        self.jobs[job["job_id"]] = job


def test_dispatch_follows_the_latest_worker_count(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr("app.tasks.celery_app.run_job_task.delay", lambda *a: sent.append("celery"))
    monkeypatch.setattr(jobs_module, "run_command", lambda *a: sent.append("background"))
    runner = AdaptiveJobRunner(make_settings(celery_broker_url="redis://127.0.0.1:6399/1"), _Store(), workers=0)
    monkeypatch.setattr(runner, "_refresh_in_background", lambda: None)

    runner.submit("render_card", {"recommendation_id": "rec_x"}, "demo", None)
    assert runner.observe_workers(1) is True and runner.name == "celery"
    runner.submit("render_card", {"recommendation_id": "rec_y"}, "demo", None)
    assert runner.observe_workers(0) is True and runner.name == "background"
    assert sent == ["background", "celery"]


def test_unreachable_broker_at_startup_still_gives_an_adaptive_runner(monkeypatch):
    def _boom(*_a, **_k):
        raise ConnectionError("broker down")

    monkeypatch.setattr("app.tasks.celery_app.celery_app.control.ping", _boom)
    runner = create_job_runner(make_settings(celery_broker_url="redis://127.0.0.1:6399/1"), _Store())
    assert isinstance(runner, AdaptiveJobRunner) and runner.name == "background"


def test_background_only_when_celery_is_not_configured():
    runner = create_job_runner(make_settings(celery_broker_url=None, job_runner="auto"), SimpleNamespace(backend="mysql"))
    assert isinstance(runner, BackgroundTaskRunner)
