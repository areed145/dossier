"""A Word document (.docx), as its sections and the tables in them.

Read from its XML, which says what is a heading, which number Word shows before a step, and what is in a table. A Word file has no
pages of its own: where they break is up to the printer.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from xml.etree import ElementTree

from .readers import CannotRead

W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
Element = ElementTree.Element

HEADING = re.compile(r"(heading [1-9]|title)", re.IGNORECASE)
ROMAN = {
    "m": 1000,
    "cm": 900,
    "d": 500,
    "cd": 400,
    "c": 100,
    "xc": 90,
    "l": 50,
    "xl": 40,
    "x": 10,
    "ix": 9,
    "v": 5,
    "iv": 4,
    "i": 1,
}
APART = {f"{W}{x}" for x in ("pPr", "rPr", "del", "moveFrom", "drawing", "pict", "object")} | {f"{MC}AlternateContent"}


@dataclass
class Part:
    """A heading and the text below it, or a table there: ``rows``, the first of which has the columns' names."""

    heading: str
    text: str = ""
    lines: list[str] = field(default_factory=list)  # its text as it is found
    rows: list[list[str]] = field(default_factory=list)


@dataclass
class _Level:
    start: int = 1
    shown: str = ""  # such as "%1.%2"
    kind: str = "decimal"


def read_word(content: bytes) -> tuple[list[Part], list[str]]:
    """The document's parts in order, and what in it wasn't read."""
    with zipfile.ZipFile(io.BytesIO(content)) as z:

        def part(name: str) -> Element | None:
            try:
                return ElementTree.fromstring(z.read(f"word/{name}.xml"))
            except KeyError:
                return None

        try:
            document, styles, numbering = part("document"), part("styles"), part("numbering")
        except (ElementTree.ParseError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:
            raise CannotRead(f"the file is damaged ({type(e).__name__})") from e
    body = document.find(f"{W}body") if document is not None else None
    if body is None:
        raise CannotRead("the file isn't a Word document")
    word = _Word(styles, numbering)
    return word.parts(body), word.problems(body)


class _Word:
    def __init__(self, styles: Element | None, numbering: Element | None) -> None:
        self.styles = {_said(s, "styleId"): s for s in styles.iter(f"{W}style")} if styles is not None else {}
        self.levels: dict[str, dict[int, _Level]] = {}  # by the list's id
        self.kind: dict[str, str] = {}  # lists of one kind count on together
        self.counts: dict[str, dict[int, int]] = {}  # by the kind
        self.again: dict[str, set[int]] = {}  # the levels at which a list, where it is first used, begins anew
        if numbering is not None:
            self._lists(numbering)

    # -- the text ----------------------------------------------------------------------------------------------------
    def parts(self, body: Element) -> list[Part]:
        out = [Part("")]
        for block in _blocks(body):
            if block.tag == f"{W}tbl":
                rows = self._table(block)
                if _has_columns(rows):
                    out += [Part(out[-1].heading, rows=rows), Part(out[-1].heading)]
                else:  # a box around a warning, or a layout
                    out[-1].lines += [" | ".join(dict.fromkeys(c for c in r if c)) for r in rows]
                continue
            text = self._paragraph(block)
            if text and self._is_heading(block):
                out.append(Part(" ".join(text.split())))
            else:
                out[-1].lines.append(text)
            for box in _boxes(block):
                out[-1].lines += [t for b in _blocks(box) for t in self._cell(b) if t]
        for p in out:
            p.text = "\n".join(p.lines).strip()
        return [Part(p.heading, p.text, rows=p.rows) for p in out if p.rows or p.text]

    def _paragraph(self, p: Element) -> str:
        text = "".join(_letters(p)).strip()
        number = self._number(p) if text else ""
        return f"{number} {text}" if number else text

    def _table(self, table: Element) -> list[list[str]]:
        rows: list[list[str]] = []
        for tr in _blocks(table, "tr"):
            row: list[str] = []
            for tc in _blocks(tr, "tc"):
                about = tc.find(f"{W}tcPr")
                down = about.find(f"{W}vMerge") if about is not None else None
                if down is not None and _said(down) in ("", "continue") and rows and len(row) < len(rows[-1]):
                    text = rows[-1][len(row)]  # it goes on from the cell above
                else:
                    text = "\n".join(t for b in _blocks(tc) for t in self._cell(b) if t)
                span = about.find(f"{W}gridSpan") if about is not None else None
                wide = int(_said(span) or 1) if span is not None else 1
                row += [text] + [""] * (min(wide, 100) - 1)
            rows.append(row)
        return rows

    def _cell(self, block: Element) -> list[str]:
        if block.tag == f"{W}tbl":
            return [" | ".join(c for c in r if c) for r in self._table(block)]
        return [self._paragraph(block)]

    def problems(self, body: Element) -> list[str]:
        out = []
        if any(x.tag in (f"{W}ins", f"{W}del") for x in body.iter()):
            out.append("it has changes that nobody has accepted yet, and is read as if somebody had")
        if n := _pictures(body):
            out.append(f"{n} picture{'s' if n > 1 else ''} in it not read")
        if any(True for _ in body.iter(f"{W}sym")):
            out.append("it has symbols of a font of their own, shown here as □")
        return out

    # -- headings and numbers ----------------------------------------------------------------------------------------
    def _chain(self, p: Element) -> Iterator[Element]:
        """The paragraph, then its style and the styles that is based on: the first that says something counts."""
        yield p
        about = p.find(f"{W}pPr/{W}pStyle")
        name, had = _said(about) if about is not None else "", set()
        while name in self.styles and name not in had:
            had.add(name)
            yield (style := self.styles[name])
            based = style.find(f"{W}basedOn")
            name = _said(based) if based is not None else ""

    def _is_heading(self, p: Element) -> bool:
        for at in self._chain(p):
            level = at.find(f"{W}pPr/{W}outlineLvl")
            if level is not None:
                return _said(level) != "9"
            name = at.find(f"{W}name")
            if name is not None and HEADING.fullmatch(_said(name)):
                return True
        return False

    def _lists(self, numbering: Element) -> None:
        kinds: dict[str, dict[int, _Level]] = {}
        styled: dict[str, str] = {}  # a kind that a list style has, by what refers to it
        for a in numbering.iter(f"{W}abstractNum"):
            own = _said(a, "abstractNumId")
            kinds[own] = {int(_said(x, "ilvl") or 0): _level(x) for x in a.iter(f"{W}lvl")}
            if (link := a.find(f"{W}numStyleLink")) is not None:
                styled[own] = f"style {_said(link)}"
            if (link := a.find(f"{W}styleLink")) is not None:
                styled[f"style {_said(link)}"] = own
        for num in numbering.iter(f"{W}num"):
            of, own = num.find(f"{W}abstractNumId"), _said(num, "numId")
            kind = _said(of) if of is not None else ""
            kind = styled.get(styled[kind], kind) if kind in styled else kind
            levels = {i: _Level(x.start, x.shown, x.kind) for i, x in kinds.get(kind, {}).items()}
            for over in num.iter(f"{W}lvlOverride"):
                i, start = int(_said(over, "ilvl") or 0), over.find(f"{W}startOverride")
                if (whole := over.find(f"{W}lvl")) is not None:
                    levels[i] = _level(whole)
                if start is not None:
                    levels.setdefault(i, _Level()).start = int(_said(start) or 1)
                    self.again.setdefault(own, set()).add(i)
            self.kind[own], self.levels[own] = kind, levels

    def _number(self, p: Element) -> str:
        """What Word shows before the paragraph, as it counts it: ``3.``, ``b)``. A bullet is a dash."""
        own = level = None
        for at in self._chain(p):
            about = at.find(f"{W}pPr/{W}numPr")
            if about is None:
                continue
            i, n = about.find(f"{W}ilvl"), about.find(f"{W}numId")
            level = int(_said(i) or 0) if level is None and i is not None else level
            if n is not None:
                own = _said(n)
                break
        levels, depth = self.levels.get(own or "", {}), level or 0
        if depth not in levels:  # no list, or numId 0, which takes a paragraph out of one
            return ""
        count = self.counts.setdefault(self.kind[own or ""], {})
        if depth in (again := self.again.get(own or "", set())):
            again.remove(depth)
            count.pop(depth, None)
        count[depth] = count.get(depth, levels[depth].start - 1) + 1
        for deeper in [d for d in count if d > depth]:
            del count[deeper]
        if levels[depth].kind == "bullet":
            return "-"
        if levels[depth].kind == "none":
            return ""

        def shown(m: re.Match[str]) -> str:
            of = levels.get(int(m[1]) - 1, _Level())
            return _written(count.get(int(m[1]) - 1, of.start), of.kind)

        return re.sub(r"%(\d)", shown, levels[depth].shown).strip()


def _said(e: Element, what: str = "val") -> str:
    return e.get(f"{W}{what}", "")


def _level(e: Element) -> _Level:
    start, shown, kind = (e.find(f"{W}{x}") for x in ("start", "lvlText", "numFmt"))
    return _Level(
        int(_said(start) or 1) if start is not None else 1,
        _said(shown) if shown is not None else "",
        _said(kind) if kind is not None else "decimal",
    )


def _blocks(e: Element, *tags: str) -> Iterator[Element]:
    """What is right below, also where a form's field or a change is around it."""
    want = {f"{W}{t}" for t in tags or ("p", "tbl")}
    for x in e:
        if x.tag in want:
            yield x
        elif x.tag in (f"{W}sdt", f"{W}sdtContent", f"{W}ins", f"{W}customXml", f"{W}moveTo", f"{W}smartTag"):
            yield from _blocks(x, *tags)


def _pictures(e: Element) -> int:
    n = 0
    for x in e:
        if x.tag in (f"{W}drawing", f"{W}pict", f"{W}object") and next(_boxes(x), None) is None:
            n += 1
        elif x.tag != f"{MC}Fallback":
            n += _pictures(x)
    return n


def _boxes(e: Element) -> Iterator[Element]:
    """The text boxes drawn in a paragraph. Word has each twice, the second time for its older versions."""
    for x in e:
        if x.tag == f"{W}txbxContent":
            yield x
        elif x.tag != f"{MC}Fallback":
            yield from _boxes(x)


def _letters(e: Element) -> Iterator[str]:
    for x in e:
        if x.tag == f"{W}t":
            yield x.text or ""
        elif x.tag == f"{W}tab":
            yield "\t"
        elif x.tag in (f"{W}br", f"{W}cr"):
            yield "\n"
        elif x.tag == f"{W}noBreakHyphen":
            yield "-"
        elif x.tag == f"{W}sym":
            yield "□"
        elif x.tag not in APART:
            yield from _letters(x)


def _has_columns(rows: list[list[str]]) -> bool:
    """Whether the first row has the columns' names: each has one, and no two the same."""
    head = rows[0] if len(rows) > 1 else []
    return len(head) > 1 and all(head) and len(set(head)) == len(head)


def _written(n: int, kind: str) -> str:
    if kind in ("lowerLetter", "upperLetter") and n > 0:
        text = chr(97 + (n - 1) % 26) * ((n - 1) // 26 + 1)
    elif kind in ("lowerRoman", "upperRoman") and n > 0:
        text, left = "", n
        for letters, worth in ROMAN.items():
            text += letters * (left // worth)
            left %= worth
    else:
        return f"{n:02}" if kind == "decimalZero" else str(n)
    return text.upper() if kind.startswith("upper") else text
