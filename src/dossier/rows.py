"""The ``rows`` reader: a table, as its rows. Each row is one fact. A table comes from a database, an Excel file or a CSV file."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from collections import Counter
from collections.abc import Iterable, Iterator
from datetime import date, datetime, time
from itertools import zip_longest
from typing import Any

import openpyxl
from openpyxl.utils import get_column_letter

from .models import Spot
from .office import opened, some
from .readers import CannotRead, Found, Names, Read, columns_said

HEAD_WITHIN = 50  # rows of titles and logos above a sheet's own column names
MOST = 20_000

Line = tuple[int, list[Any]]  # a row's number in the file, and its cells
Row = tuple[str, dict[str, Any]]  # the same number, and its cells by the names of their columns


class RowsReader:
    """``key`` has the columns that tell one row from another; a file can do without, and then a row goes by its number. ``names``
    has those whose value names a thing. ``sheet`` is one sheet of an Excel file, or several with the same columns. ``delimiter``
    parts a CSV file's columns, when it can't be told."""

    version = "1"

    def __init__(
        self,
        key: list[str] | None = None,
        names: list[str] | None = None,
        sheet: str | list[str] | None = None,
        delimiter: str | None = None,
    ) -> None:
        self.key, self.columns = key or [], names or []
        self.sheets = [sheet] if isinstance(sheet, str) else sheet or []
        if delimiter is not None and len(delimiter) != 1:
            raise ValueError("`delimiter` is one character")
        self.delimiter = delimiter

    def read(self, content: bytes, media: str, names: Names) -> Read:
        if media == "application/json":  # a database's table
            rows = [(str(n), row) for n, row in enumerate(json.loads(content), 1)]
            return Read(self._facts(rows, None, names, []))
        facts: list[Found] = []
        problems: list[str] = []
        for sheet, lines in self._excel(content, problems) if opened(content) else [(None, self._csv(content, problems))]:
            facts += self._facts(self._table(lines, sheet, problems), sheet, names, problems)
        return Read(facts, problems=problems)

    def _facts(self, rows: Iterable[Row], sheet: str | None, names: Names, problems: list[str]) -> list[Found]:
        facts, seen, without = [], set(), []
        for number, row in rows:
            if missing := [c for c in [*self.key, *self.columns] if c not in row]:
                raise CannotRead(f"the table has no column {', '.join(missing)}")
            key = " ".join(str(row[c]) for c in self.key) if self.key else number
            if self.key and all(row[c] in (None, "") for c in self.key):  # a total, or a remark below the table
                without.append(number)
                continue
            if key in seen:
                raise CannotRead(f"two rows have the key {key}: {', '.join(self.key)} doesn't tell them apart")
            seen.add(key)
            text, said = columns_said(row, self.columns, names)
            facts.append(Found("row", text, Spot(row=key, heading=sheet or None), said, row))
        if without:
            problems.append(f"{_in(sheet)}row {some(without)} left out, with no {', '.join(self.key)}")
        return facts

    def _table(self, lines: Iterable[Line], sheet: str | None, problems: list[str]) -> Iterator[Row]:
        """Each row by the names of its columns, which are the first row that has every column the setup names."""
        needs, head, above, n = {*self.key, *self.columns}, None, 0, 0
        for number, cells in lines:
            if all(c in (None, "") for c in cells):
                continue
            if head is None:
                said = [str(c).strip() if c is not None else "" for c in cells]
                above += 1
                if needs <= set(said):
                    head = _columns(said)
                elif above >= HEAD_WITHIN:
                    break
                continue
            n += 1
            if n > MOST:
                raise CannotRead(f"{_in(sheet)}it has more than {MOST:,} rows")
            row = {
                c or f"column {get_column_letter(i)}": v
                for i, (c, v) in enumerate(zip_longest(head, cells), 1)
                if c or v not in (None, "")
            }
            yield str(number), row
        if head is None:
            why = f"no row has the columns {', '.join(sorted(needs))}" if above else "it is empty"
            raise CannotRead(f"{_in(sheet)}{why}")

    # -- files -------------------------------------------------------------------------------------------------------
    def _excel(self, content: bytes, problems: list[str]) -> Iterator[tuple[str, Iterable[Line]]]:
        try:
            book = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
            sums = openpyxl.load_workbook(io.BytesIO(content), read_only=True)  # with each formula, not its value
        except (KeyError, ValueError, OSError, zipfile.BadZipFile) as e:
            raise CannotRead(f"it doesn't open as an Excel file ({type(e).__name__})") from e
        there = [s.title for s in book.worksheets]
        if lost := [s for s in self.sheets if s not in there]:
            raise CannotRead(f"it has no sheet {', '.join(lost)}: it has {', '.join(there)}")
        if not self.sheets and len(there) > 1:
            problems.append(
                f"only the sheet {there[0]} is read, and not {', '.join(there[1:])}: name them in the setup as `sheet`"
            )
        for name in self.sheets or there[:1]:
            blank: list[str] = []
            yield name, self._cells(book[name], sums[name], blank)
            if blank:
                problems.append(f"{_in(name)}the formula in {some(blank)} has no value saved: open it in Excel and save it")

    @staticmethod
    def _cells(sheet: Any, sums: Any, blank: list[str]) -> Iterator[Line]:
        for s in (sheet, sums):
            s.reset_dimensions()  # some programs write that a sheet is one cell
        for number, (row, formulas) in enumerate(zip(sheet.iter_rows(), sums.iter_rows(), strict=True), 1):
            for value, formula in zip(row, formulas, strict=True):
                if value.value is None and formula.value is not None:
                    blank.append(f"{formula.column_letter}{number}")
            yield number, [_plain(c.value) for c in row]

    def _csv(self, content: bytes, problems: list[str]) -> Iterator[Line]:
        text = _decoded(content, problems)
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=self.delimiter or _delimiter(text))
        try:
            for cells in reader:
                yield reader.line_num, [c.strip() for c in cells]
        except csv.Error as e:
            raise CannotRead(f"line {reader.line_num} isn't CSV: {e}") from e


def _in(sheet: str | None) -> str:
    return f"{sheet}: " if sheet else ""


def _columns(said: list[str]) -> list[str]:
    """The columns' names, with a number after one that is there twice."""
    count: Counter[str] = Counter()
    out = []
    for c in said:
        count[c] += bool(c)
        out.append(f"{c} ({count[c]})" if count[c] > 1 else c)
    return out


def _plain(v: Any) -> Any:
    if isinstance(v, datetime) and v.time() == time():
        return v.date().isoformat()
    if isinstance(v, datetime | date | time):
        return v.isoformat()
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return v.strip() if isinstance(v, str) else v if isinstance(v, int | float | bool | None) else str(v)


def _decoded(content: bytes, problems: list[str]) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16", "replace")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        problems.append("it isn't UTF-8, and was read as Windows text: look at letters such as é and °")
        return content.decode("cp1252", "replace")


def _delimiter(text: str) -> str:
    """The one that parts the first lines into the most columns, the same number in most of them."""

    def fits(d: str) -> tuple[int, int]:
        rows = [
            len(r) for _, r in zip(range(HEAD_WITHIN), csv.reader(io.StringIO(text, newline=""), delimiter=d), strict=False) if r
        ]
        [(width, times)] = Counter(rows).most_common(1) or [(1, 0)]
        return (times if width > 1 else 0), width

    try:
        return max(",;\t|", key=fits)
    except csv.Error:
        return ","
