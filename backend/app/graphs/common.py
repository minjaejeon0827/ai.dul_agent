"""LangGraph 공통 유틸리티.

- ``logged_node``: 노드 실행 시작·종료·소요 시간·예외를 로그로 남기는 데코레이터
  (참고 코드 agentic_rag 의 ``logged_node`` 패턴을 비동기·try-except-finally 로 확장).
- ``EventBus``: 가드 판정 이벤트를 구독자(감사 로그 저장, 메트릭)에게 전달하는 옵저버.

디자인 패턴:
    - 데코레이터(Decorator): 노드 함수의 로직을 바꾸지 않고 로깅·계측을 덧입힙니다.
    - 옵저버(Observer): 가드 판정 결과를 여러 구독자에게 느슨하게 전달합니다.
"""

from __future__ import annotations

import functools
import logging
import time
from collections import defaultdict
from collections.abc import Awaitable, Callable
from typing import Any

logger = logging.getLogger("aidul.graph")

NodeFn = Callable[[dict], Awaitable[dict]]


def logged_node(name: str) -> Callable[[NodeFn], NodeFn]:
    """노드 함수에 로깅·계측을 덧입히는 데코레이터.

    Args:
        name: 로그에 표시할 노드 이름(예: ``quote.input_guard``).

    Returns:
        데코레이터.
    """

    def decorator(fn: NodeFn) -> NodeFn:
        @functools.wraps(fn)
        async def wrapper(state: dict) -> dict:
            start = time.perf_counter()
            logger.debug("노드 시작 %s", name)
            update: dict = {}
            try:
                update = await fn(state)
                return update
            except Exception:
                logger.exception("노드 실패 %s", name)
                raise
            finally:
                elapsed = (time.perf_counter() - start) * 1000
                trace = list(state.get("trace", []))
                trace.append({"node": name, "ms": round(elapsed, 2)})
                if isinstance(update, dict):
                    update.setdefault("trace", trace)
                logger.debug("노드 종료 %s (%.1fms)", name, elapsed)

        return wrapper

    return decorator


class EventBus:
    """간단한 동기 이벤트 버스(옵저버 패턴)."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[Callable[[dict], Any]]] = defaultdict(list)

    def subscribe(self, topic: str, handler: Callable[[dict], Any]) -> None:
        """토픽 구독."""
        self._subscribers[topic].append(handler)

    def publish(self, topic: str, payload: dict) -> None:
        """이벤트 발행. 구독자 오류가 본 흐름을 깨지 않도록 격리합니다."""
        for handler in self._subscribers.get(topic, []):
            try:
                handler(payload)
            except Exception:
                logger.exception("이벤트 구독자 처리 실패 topic=%s", topic)
