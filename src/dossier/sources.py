"""Record sources: where documents and tables come from. A source type is a plug-in in the ``dossier.sources`` group.

``folder`` has the files of a folder, and ``database`` the tables of a database. Both only read. Where they are is in the node's
own file, by name, so a site's setup can't point Dossier at any path or address it likes.
"""

from __future__ import annotations

import contextlib
import json
import mimetypes
import os
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

from .config import Config
from .models import CopyRule, DocumentRule, LimitRule, SourceRule, TableRule, glob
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
    """``items`` raises ``SourceAway`` when it can't have them all, after those it has. ``asks_for`` says whether the setup still
    asks for a document, so that one which it no longer asks for isn't missed."""

    def items(self) -> Iterator[Item]: ...
    def asks_for(self, key: str) -> bool: ...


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
        self.fit = [glob(r.match) for r in rule.documents]
        self.ways = [_folders(r.match) for r in rule.documents]
        self.deep = any(deep for _, deep in self.ways)

    def items(self) -> Iterator[Item]:
        if not self.root.is_dir():
            raise SourceAway(f"the folder {self.root} isn't there")
        self.shut: list[str] = []
        for path, key in self._files(self.root, "", self.root.resolve()):
            if (rule := self._rule(key)) is not None:
                yield self._item(path, key, rule)
        if self.shut:  # said last, so that the rest is read. What is in there isn't gone
            raise SourceAway(f"Dossier may not look into {', '.join(self.shut[:5])}{' and more' if self.shut[5:] else ''}")

    def asks_for(self, key: str) -> bool:
        return self._rule(key) is not None

    def _rule(self, key: str) -> DocumentRule | None:
        return next((r for r, fit in zip(self.rules, self.fit, strict=True) if fit.fullmatch(key)), None)

    def _files(self, folder: Path, below: str, root: Path) -> Iterator[tuple[Path, str]]:
        """The files of a folder and of those in it that a rule could fit, by name. Never out of the root by a link, or round."""
        try:
            entries = sorted(os.scandir(folder), key=lambda e: e.name)
        except OSError:
            self.shut.append(below or ".")
            return
        for e in entries:
            key = below + e.name.encode("utf-8", "backslashreplace").decode()  # a name can have bytes that are no text
            try:
                named = any(way.fullmatch(key) for way, _ in self.ways)
                if link := e.is_symlink():
                    to = Path(e.path).resolve()
                    if not to.is_relative_to(root) or folder.resolve().is_relative_to(to):
                        continue
                if e.is_file():
                    yield Path(e.path), key
                elif e.is_dir() and (named or (self.deep and not link)):  # `**` follows no links, or it could go round
                    yield from self._files(Path(e.path), key + "/", root)
            except (OSError, RuntimeError):  # a link in a circle, or a name that went as this looked
                continue

    def _item(self, path: Path, key: str, r: DocumentRule) -> Item:
        media = "text/markdown" if path.suffix.lower() == ".md" else mimetypes.guess_type(path.name)[0]
        about = {"copies": r.copies, "limits": r.limits}
        title = _title(Path(key).stem)
        item = Item(key, title, r.type, r.reader, media or "application/octet-stream", None, **about)  # type: ignore[arg-type]
        try:
            if (size := path.stat().st_size) > self.largest:
                item.problem = f"it has {size:,} bytes, and this node reads up to {self.largest:,}"
            else:
                item.content = path.read_bytes()
        except OSError as e:
            item.problem = f"the file can't be read ({e.strerror or type(e).__name__})"
        return item


def _folders(match: str) -> tuple[re.Pattern[str], bool]:
    """The folders that a rule names on the way to its files, and whether they can be in any below those."""
    parts = match.split("/")
    named = parts[: parts.index("**")] if "**" in parts else parts[:-1]
    way = ""
    for p in reversed(named):
        way = f"{glob(p).pattern}(?:/{way})?" if way else glob(p).pattern
    return re.compile(way or r"(?!)"), "**" in parts


def _quoted(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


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
        self.url, self.tables, self.seconds = url, rule.tables, min(cfg.seconds, 300)

    def asks_for(self, key: str) -> bool:
        return any(t.table == key for t in self.tables)

    @contextlib.contextmanager
    def _open(self) -> Iterator[Any]:
        if self.url.startswith("sqlite:///"):
            path = Path(self.url.removeprefix("sqlite:///"))
            if not path.is_file():
                raise SourceAway(f"the database {path} isn't there")
            conn: Any = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
            try:
                conn.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
            except sqlite3.Error as e:  # such as one in WAL mode, in a folder that Dossier can't write to
                conn.close()
                raise SourceAway(f"the database {path} can't be read ({e})") from e
        else:
            import psycopg

            options = f"-c default_transaction_read_only=on -c statement_timeout={self.seconds}s"
            conn = psycopg.connect(self.url, connect_timeout=10, options=options, autocommit=True)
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
        what = ", ".join(map(_quoted, t.columns)) or "*"
        where = ".".join(map(_quoted, t.table.split(".")))
        cur = conn.cursor()
        try:
            cur.execute(f"SELECT * FROM {where} LIMIT 0")
            if lost := [c for c in t.columns if c not in {d[0] for d in cur.description}]:
                item.problem = f"it has no column {', '.join(lost)}"  # SQLite would answer with the name itself
                return item
            cur.execute(f"SELECT {what} FROM {where} LIMIT {t.most + 1}")
            cols, rows = [d[0] for d in cur.description], cur.fetchall()
        except Exception as e:  # each driver has its own errors; the rest of the tables can still be read
            item.problem = f"the table can't be read ({type(e).__name__})"
            return item
        if len(rows) > t.most:
            item.problem = f"it has more than {t.most:,} rows: choose a view with fewer, or raise `most`"
            return item
        told = sorted(json.dumps(dict(zip(cols, r, strict=True)), default=_json, ensure_ascii=False) for r in rows)
        item.content = f"[{','.join(told)}]".encode()  # sorted, so that the same rows in another order are the same version
        return item
