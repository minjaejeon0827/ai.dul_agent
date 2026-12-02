"""MySQL 연결 관리 (PyMySQL + DBUtils 커넥션 풀).

SQLAlchemy(사용 금지) 대신 PyMySQL 로 직접 접근합니다.
SQL 인젝션은 **항상 파라미터 바인딩(%s)** 으로 원천 차단합니다(문자열 포매팅 금지).

비동기 처리:
    PyMySQL 은 동기 드라이버이므로 ``asyncio.to_thread`` 로 스레드 풀에 위임합니다.
    (Part 4 Chapter 6: async 함수 안에서 블로킹 코드를 직접 실행하면 이벤트 루프가 멈춤)

디자인 패턴:
    - 싱글톤(Singleton): ``MySQLPool.instance()`` 로 프로세스당 풀 1개.
    - 프록시(Proxy): ``MySQLPool`` 이 실제 커넥션 생성·반납을 대신 관리합니다.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pymysql
from dbutils.pooled_db import PooledDB
from pymysql.cursors import DictCursor

from app.core.config import Settings, get_settings

logger = logging.getLogger(__name__)

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


class MySQLPool:
    """PyMySQL 커넥션 풀 래퍼.

    Attributes:
        settings: 설정 객체.
    """

    _instance: "MySQLPool | None" = None
    _lock = threading.Lock()

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        connect_kwargs: dict[str, Any] = dict(
            user=settings.mysql_user,
            password=settings.mysql_password.get_secret_value(),
            database=settings.mysql_database,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
            connect_timeout=5,
            read_timeout=10,
            write_timeout=10,
        )
        if settings.mysql_unix_socket:
            connect_kwargs["unix_socket"] = settings.mysql_unix_socket
        else:
            connect_kwargs["host"] = settings.mysql_host
            connect_kwargs["port"] = settings.mysql_port
        self._pool = PooledDB(
            creator=pymysql,
            maxconnections=settings.mysql_pool_size,
            mincached=1,
            blocking=True,
            ping=1,
            **connect_kwargs,
        )
        logger.info("MySQL 커넥션 풀 생성 db=%s size=%s", settings.mysql_database, settings.mysql_pool_size)

    @classmethod
    def instance(cls, settings: Settings | None = None) -> "MySQLPool":
        """풀 싱글톤을 반환합니다(더블 체크 락킹)."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = cls(settings or get_settings())
        return cls._instance

    @classmethod
    def reset(cls) -> None:
        """테스트용: 싱글톤을 초기화합니다."""
        with cls._lock:
            if cls._instance is not None:
                try:
                    cls._instance._pool.close()
                finally:
                    cls._instance = None

    @contextmanager
    def connection(self) -> Iterator[pymysql.connections.Connection]:
        """트랜잭션 컨텍스트. 정상 종료 시 commit, 예외 시 rollback, 항상 반납합니다.

        Yields:
            PyMySQL 커넥션.
        """
        conn = self._pool.connection()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            logger.exception("MySQL 트랜잭션 롤백")
            raise
        finally:
            conn.close()  # 풀로 반납

    def fetch_all(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        """SELECT 결과 전체를 반환합니다(파라미터 바인딩 필수)."""
        with self.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, params or ())
            return list(cur.fetchall())

    def fetch_one(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        """SELECT 결과 한 행을 반환합니다."""
        with self.connection() as conn, conn.cursor() as cur:
            cur.execute(sql, params or ())
            return cur.fetchone()

    def execute(self, sql: str, params: Sequence[Any] | None = None) -> int:
        """INSERT/UPDATE/DELETE 를 실행하고 영향받은 행 수를 반환합니다."""
        with self.connection() as conn, conn.cursor() as cur:
            return cur.execute(sql, params or ())

    def execute_many(self, sql: str, rows: Sequence[Sequence[Any]]) -> int:
        """여러 행을 한 트랜잭션에서 실행합니다."""
        if not rows:
            return 0
        with self.connection() as conn, conn.cursor() as cur:
            return cur.executemany(sql, rows)

    async def afetch_all(self, sql: str, params: Sequence[Any] | None = None) -> list[dict[str, Any]]:
        """``fetch_all`` 의 비동기 버전(스레드 위임)."""
        return await asyncio.to_thread(self.fetch_all, sql, params)

    async def afetch_one(self, sql: str, params: Sequence[Any] | None = None) -> dict[str, Any] | None:
        """``fetch_one`` 의 비동기 버전."""
        return await asyncio.to_thread(self.fetch_one, sql, params)

    async def aexecute(self, sql: str, params: Sequence[Any] | None = None) -> int:
        """``execute`` 의 비동기 버전."""
        return await asyncio.to_thread(self.execute, sql, params)

    def ping(self) -> bool:
        """헬스체크용 연결 확인."""
        try:
            return self.fetch_one("SELECT 1 AS ok") is not None
        except Exception:
            logger.warning("MySQL ping 실패")
            return False

    def apply_schema(self, schema_path: Path = SCHEMA_PATH) -> None:
        """schema.sql 을 적용합니다(CREATE TABLE IF NOT EXISTS 이므로 멱등).

        Args:
            schema_path: 스키마 파일 경로.
        """
        statements = [s.strip() for s in schema_path.read_text(encoding="utf-8").split(";") if s.strip()]
        with self.connection() as conn, conn.cursor() as cur:
            for stmt in statements:
                lines = [ln for ln in stmt.splitlines() if not ln.strip().startswith("--")]
                body = "\n".join(lines).strip()
                if body:
                    cur.execute(body)
        logger.info("스키마 적용 완료 (%d statements)", len(statements))
