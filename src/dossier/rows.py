"""The ``rows`` reader: a table, as its rows. Each row is one fact, with its key to find it by."""

from __future__ import annotations

import json
from typing import Any

from .models import Spot
from .readers import CannotRead, Found, Names, Read, columns_said


class RowsReader:
    version = "1"

    def __init__(self, key: list[str], names: list[str] | None = None) -> None:
        self.key, self.columns = key, names or []

    def read(self, content: bytes, media: str, names: Names) -> Read:
        rows: list[dict[str, Any]] = json.loads(content)
        facts, seen = [], set()
        for row in rows:
            if missing := [c for c in [*self.key, *self.columns] if c not in row]:
                raise CannotRead(f"the table has no column {', '.join(missing)}")
            key = " ".join(str(row[c]) for c in self.key)
            if key in seen:
                raise CannotRead(f"two rows have the key {key}: {', '.join(self.key)} doesn't tell them apart")
            seen.add(key)
            text, said = columns_said(row, self.columns, names)
            facts.append(Found("row", text, Spot(row=key), said, row))
        return Read(facts)
