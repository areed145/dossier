"""Readers: what turns a version of a document into facts. A reader is a plug-in in the ``dossier.readers`` group.

A reader copies down what is there, with where it is, and nothing else. It is never told which things exist, so it can't find one
that isn't in the document, and it says in ``problems`` what it could not read.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any, Protocol

from .models import Spot
from .plugins import load


class CannotRead(Exception):
    """The reader can't make anything of this file. It says why, for a person."""


@dataclass
class Said:
    """A name in a fact, as written, and its part in it: ``start`` and ``end`` of a connection, ``thing`` when a map's
    feature is that thing or Lattice gets a copy of what is said of it, else ``about``."""

    text: str
    role: str = "about"


@dataclass
class Found:
    kind: str
    text: str
    spot: Spot
    names: list[Said] = field(default_factory=list)
    data: dict[str, Any] = field(default_factory=dict)
    confidence: float = 1.0
    copies: dict[str, dict[str, Any]] = field(default_factory=dict)  # for Lattice, by the name of the thing
    limits: list[dict[str, Any]] = field(default_factory=list)  # for Sigint to compare with its own


@dataclass
class Read:
    facts: list[Found]
    pages: int = 0
    problems: list[str] = field(default_factory=list)


def _plain(v: Any) -> Any:
    """Without what no store or JSON takes: half a character, a zero byte, and numbers that are none."""
    if isinstance(v, str):
        return v.replace("\0", "").encode("utf-8", "replace").decode() if not v.isascii() or "\0" in v else v
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {_plain(k): _plain(x) for k, x in v.items()}
    return [_plain(x) for x in v] if isinstance(v, list | tuple) else v


def clean(read: Read) -> None:
    read.problems = [_plain(p) for p in read.problems]
    for f in read.facts:
        f.text, f.data = _plain(f.text), _plain(f.data)
        f.spot = f.spot.model_copy(update=_plain(f.spot.model_dump(include={"heading", "row", "feature"})))
        for n in f.names:
            n.text = _plain(n.text)
        f.names = [n for n in f.names if n.text]


class Names:
    """The names to look for in a text, from the site's patterns."""

    def __init__(self, patterns: list[str]) -> None:
        self.any = re.compile("|".join(f"(?:{p})" for p in patterns))

    def spans(self, text: str) -> Iterator[tuple[int, int, str]]:
        """Each name that stands on its own: ``W-101`` isn't in ``SW-101`` or ``W-1012``."""
        for m in self.any.finditer(text):
            before, after = text[m.start() - 1 : m.start()], text[m.end() : m.end() + 1]
            if not (before.isalnum() or after.isalnum() or before == "-"):
                yield m.start(), m.end(), m[0]

    def said(self, text: str) -> list[Said]:
        return [Said(t) for t in dict.fromkeys(name for _, _, name in self.spans(text))]

    def whole(self, text: str) -> bool:
        return self.any.fullmatch(text) is not None


def columns_said(told: dict[str, Any], columns: list[str], names: Names, own: str | None = None) -> tuple[str, list[Said]]:
    """What a row or a feature says, in words, and the names in it: the whole value of ``columns``, and any in the other texts but
    its ``own`` name. A taxiway called A1 isn't about gate A1."""
    told = {k: v for k, v in told.items() if v is not None and v != ""}
    whole = [Said(str(told[c]).strip()) for c in columns if c in told]
    free = [s for k, v in told.items() if k not in columns and k != own and isinstance(v, str) for s in names.said(v)]
    text = "; ".join(f"{k.replace('_', ' ').strip()}: {v}" for k, v in told.items())
    return text, list({s.text: s for s in [*whole, *free] if s.text}.values())


class Reader(Protocol):
    """``version`` changes whenever the reader would read the same file differently, so that files are read again."""

    @property
    def version(self) -> str: ...

    def read(self, content: bytes, media: str, names: Names) -> Read: ...


def build_reader(spec: dict[str, Any]) -> Reader:
    options = dict(spec)
    kind = options.pop("type", None)
    if not kind:
        raise ValueError("a reader needs a type")
    reader: Reader = load("dossier.readers", str(kind))(**options)
    return reader
