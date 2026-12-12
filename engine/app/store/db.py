"""SQLite access with the single-writer pattern (PRODUCTION_PLAN §A12.6 C1).

One connection, serialized by a lock: every write in the engine process goes through it.
Job workers running in other processes never touch the DB; they report to the parent,
which writes. WAL + busy_timeout keep external readers (CLI tools, tests) happy.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app.store.migrate import connect, migrate


class Database:
    """SQLite connection with WAL, migrations and simple query helpers."""
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        migrate(self.path)
        self._conn = connect(self.path, shared=True)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self._conn_closed = False

    # sqlite3 connections created in one thread are used from many: guarded by _lock.
    def execute(self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> int:
        """Run a write statement; returns rowcount."""
        with self._lock:
            return self._conn.execute(sql, params).rowcount

    def insert(self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()) -> int | None:
        with self._lock:
            return self._conn.execute(sql, params).lastrowid

    def query(
        self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()
    ) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()

    def query_one(
        self, sql: str, params: tuple[Any, ...] | dict[str, Any] = ()
    ) -> sqlite3.Row | None:
        with self._lock:
            return self._conn.execute(sql, params).fetchone()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")

    def close(self) -> None:
        with self._lock:
            if not self._conn_closed:
                self._conn_closed = True
                self._conn.close()
