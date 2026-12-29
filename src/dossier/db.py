"""Storage: SQLite for local runs, Postgres at a hub. One small wrapper so the service code writes SQL once.

``Database("sqlite:///var/lib/dossier/dossier.db")``, ``Database("postgresql://dossier@db/dossier")``, ``Database("memory")``.
Write SQL with ``?`` placeholders; the wrapper turns them into ``%s`` for Postgres. In DDL, ``{serial}`` becomes the
dialect's auto-increment primary key.
"""

from __future__ import annotations

import contextlib
import json
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from importlib.resources import files
from pathlib import Path
from typing import Any


def now() -> datetime:
    return datetime.now(UTC)


def iso(t: datetime | None) -> str | None:
    return t.astimezone(UTC).isoformat(timespec="milliseconds") if t else None


def parse_time(v: Any) -> datetime | None:
    if v is None or isinstance(v, datetime):
        return v
    return datetime.fromisoformat(str(v))


def dumps(v: Any) -> str:
    return json.dumps(v, sort_keys=True, default=str)


def loads(v: Any) -> Any:
    return json.loads(v) if isinstance(v, str | bytes) else v


class Database:
    def __init__(self, url: str | None = None) -> None:
        url = url or "memory"
        self.url = url
        self._lock = threading.RLock()
        self._holder: int | None = None  # the thread whose transaction is open
        self._reading = threading.Lock()
        self._depth = 0
        if url.startswith(("postgres://", "postgresql://")):
            self.dialect = "postgres"
        else:
            self.dialect = "sqlite"
            path = ":memory:" if url == "memory" else url.removeprefix("sqlite:///")
            if path != ":memory:":
                Path(path).parent.mkdir(parents=True, exist_ok=True)
            self.path = path
        self._conn: Any = self._open()
        # Reading has a connection of its own, so that nobody waits for a large document to be written.
        self._reader: Any = None if self.dialect == "sqlite" and self.path == ":memory:" else self._open(reading=True)

    def _open(self, reading: bool = False) -> Any:
        if self.dialect == "postgres":
            import psycopg

            return psycopg.connect(self.url, autocommit=reading)
        conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=30)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def _sql(self, sql: str) -> str:
        return sql.replace("?", "%s") if self.dialect == "postgres" else sql

    def script(self, ddl: str) -> None:
        serial = "BIGSERIAL PRIMARY KEY" if self.dialect == "postgres" else "INTEGER PRIMARY KEY AUTOINCREMENT"
        with self.transaction() as cur:
            for stmt in ddl.replace("{serial}", serial).split(";"):
                if stmt.strip():
                    cur.execute(stmt)

    @contextmanager
    def transaction(self) -> Iterator[Any]:
        """One transaction; nested calls join the outer one."""
        with self._lock:
            outer = self._depth == 0
            if outer and self.dialect == "postgres" and self._conn.closed:  # the server was started again since
                self._conn = self._open()
            cur = self._conn.cursor()
            if outer and self.dialect == "sqlite":
                cur.execute("BEGIN")
            self._depth += 1
            self._holder = threading.get_ident()
            try:
                yield cur
            except BaseException:
                self._leave()
                if outer:
                    with contextlib.suppress(Exception):  # a connection that is gone has nothing to take back
                        self._conn.rollback()
                raise
            self._leave()
            if outer:
                self._conn.commit()

    def _leave(self) -> None:
        self._depth -= 1
        if not self._depth:
            self._holder = None

    def migrate(self) -> None:
        """Apply the numbered files in ``migrations/`` that this store hasn't had, in order."""
        self.script("CREATE TABLE IF NOT EXISTS schema_migrations (name TEXT PRIMARY KEY, at TEXT NOT NULL)")
        had = {r["name"] for r in self.query("SELECT name FROM schema_migrations")}
        for f in sorted(files("dossier").joinpath("migrations").iterdir(), key=lambda f: f.name):
            if f.name.endswith(".sql") and f.name not in had:
                with self.transaction():
                    self.script(f.read_text())
                    self.execute("INSERT INTO schema_migrations (name, at) VALUES (?, ?)", (f.name, iso(now())))

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        with self.transaction() as cur:
            cur.execute(self._sql(sql), tuple(params))
            return int(cur.rowcount or 0)

    def many(self, sql: str, rows: Sequence[Sequence[Any]]) -> None:
        """The same for each row, in one go."""
        if rows:
            with self.transaction() as cur:
                cur.executemany(self._sql(sql), rows)

    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
        if self._reader is None or self._holder == threading.get_ident():  # what it has written itself is only there
            with self.transaction() as cur:
                return self._rows(cur, sql, params)
        with self._reading:
            if self.dialect == "postgres" and self._reader.closed:
                self._reader = self._open(reading=True)
            return self._rows(self._reader.cursor(), sql, params)

    def _rows(self, cur: Any, sql: str, params: Sequence[Any]) -> list[dict[str, Any]]:
        cur.execute(self._sql(sql), tuple(params))
        cols = [d[0] for d in cur.description or ()]
        return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]

    def one(self, sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    def close(self) -> None:
        with self._lock, self._reading:
            self._conn.close()
            if self._reader is not None:
                self._reader.close()
