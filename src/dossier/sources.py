"""Record sources: where documents and tables come from. A source type is a plug-in in the ``dossier.sources`` group.

``folder`` has the files of a folder, and ``database`` the tables of a database. Both only read. Where they are is in the node's
own file, by name, so a site's setup can't point Dossier at any path or address it likes.
"""

from __future__ import annotations

import contextlib
import json
import mimetypes
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from .config import Config
from .models import CopyRule, LimitRule, SourceRule, TableRule
from .plugins import load


class SourceAway(Exception):
    """The source can't be reached or read now. Nothing it had before is taken as gone."""


@dataclass
class Item:
    """A document as its source has it now."""

    key: str
    title: str
    type: str
    reader: dict[str, Any]
    media: str
    content: bytes | None
    problem: str | None = None  # why there is no content
    copies: list[CopyRule] = field(default_factory=list)  # what Lattice gets a copy of
    limits: list[LimitRule] = field(default_factory=list)  # which values are limits


class RecordSource(Protocol):
    def items(self) -> Iterator[Item]: ...


def build_source(rule: SourceRule, cfg: Config) -> RecordSource:
    source: RecordSource = load("dossier.sources", rule.type)(rule, cfg)
    return source


class Folder:
    """The files of one folder that a rule fits. The first rule that fits a file has it."""

    def __init__(self, rule: SourceRule, cfg: Config) -> None:
        if rule.at not in cfg.folders:
            raise ValueError(
                f"source {rule.name!r} is at folder {rule.at!r}, which isn't one of this node's: "
                f"{', '.join(sorted(cfg.folders)) or 'it has none'}"
            )
        if not rule.documents:
            raise ValueError(f"source {rule.name!r} is a folder, and says nothing about which documents")
        self.root, self.rules, self.largest = Path(cfg.folders[rule.at]), rule.documents, cfg.largest

    def items(self) -> Iterator[Item]:
        if not self.root.is_dir():
            raise SourceAway(f"the folder {self.root} isn't there")
        root, had = self.root.resolve(), set()
        for r in self.rules:
            for path in sorted(self.root.glob(r.match)):
                key = path.relative_to(self.root).as_posix()
                if key in had or not path.is_file() or not path.resolve().is_relative_to(root):  # never out by a link
                    continue
                had.add(key)
                media = "text/markdown" if path.suffix.lower() == ".md" else mimetypes.guess_type(path.name)[0]
                item = Item(
                    key,
                    _title(path.stem),
                    r.type,
                    r.reader,
                    media or "application/octet-stream",
                    None,
                    copies=r.copies,
                    limits=r.limits,
                )
                if (size := path.stat().st_size) > self.largest:
                    item.problem = f"it has {size:,} bytes, and this node reads up to {self.largest:,}"
                else:
                    item.content = path.read_bytes()
                yield item


def _title(stem: str) -> str:
    return stem.replace("_", " ").strip()


def _json(v: Any) -> Any:
    if isinstance(v, datetime | date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    if isinstance(v, bytes | memoryview):
        return f"<{len(bytes(v))} bytes>"
    return str(v)


class Tables:
    """Tables of a database, each as one document whose rows are its facts. The connection can only read."""

    def __init__(self, rule: SourceRule, cfg: Config) -> None:
        url = cfg.databases.get(rule.at)
        if url is None:
            raise ValueError(
                f"source {rule.name!r} is at database {rule.at!r}, which isn't one of this node's: "
                f"{', '.join(sorted(cfg.databases)) or 'it has none'}"
            )
        if not url.startswith(("sqlite:///", "postgresql://", "postgres://")):
            raise ValueError(f"database {rule.at!r} is neither SQLite nor Postgres")
        if not rule.tables:
            raise ValueError(f"source {rule.name!r} is a database, and names no tables")
        self.url, self.tables = url, rule.tables

    @contextlib.contextmanager
    def _open(self) -> Iterator[Any]:
        if self.url.startswith("sqlite:///"):
            path = Path(self.url.removeprefix("sqlite:///"))
            if not path.is_file():
                raise SourceAway(f"the database {path} isn't there")
            conn: Any = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
        else:
            import psycopg

            conn = psycopg.connect(self.url, connect_timeout=10, options="-c default_transaction_read_only=on")
        try:
            yield conn
        finally:
            conn.close()

    def items(self) -> Iterator[Item]:
        try:
            with self._open() as conn:
                for t in self.tables:
                    yield self._table(conn, t)
        except SourceAway:
            raise
        except Exception as e:  # each driver has its own errors; none of theirs is ours to tell apart
            raise SourceAway(f"the database can't be read ({type(e).__name__})") from e  # its text can have the address in it

    def _table(self, conn: Any, t: TableRule) -> Item:
        reader = {"type": "rows", "key": t.key, "names": t.names}
        item = Item(
            t.table, t.title or _title(t.table), t.type, reader, "application/json", None, copies=t.copies, limits=t.limits
        )
        what = ", ".join(f'"{c}"' for c in t.columns) or "*"
        where = ".".join(f'"{p}"' for p in t.table.split("."))
        cur = conn.cursor()
        cur.execute(f"SELECT {what} FROM {where} LIMIT {t.most + 1}")
        cols, rows = [d[0] for d in cur.description], cur.fetchall()
        if len(rows) > t.most:
            item.problem = f"it has more than {t.most:,} rows: choose a view with fewer, or raise `most`"
            return item
        told = sorted(json.dumps(dict(zip(cols, r, strict=True)), default=_json, ensure_ascii=False) for r in rows)
        item.content = f"[{','.join(told)}]".encode()  # sorted, so that the same rows in another order are the same version
        return item
