"""The ``text`` reader: a procedure or a manual, as its sections. Markdown, plain text, Word, PDF, and pictures
of pages.

Each section is one fact, a ``passage``, with its heading and its page, or its line in a text file. What was
read from a picture says so.
"""

from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass, field
from statistics import median
from typing import Any

import pdfplumber

from . import scan
from .models import Spot
from .office import opened
from .readers import CannotRead, Found, Names, Read
from .word import read_word

MARKDOWN = re.compile(r"^#{1,6}\s+(.*?)\s*#*$")
NUMBERED = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][^\n]{0,80}$")
BESIDE = "page {} is a picture with text behind it, which another program recognized: look at the page before you rely on it"
UNDOTTED = re.compile(r"\d+(?:\.\d+)*\s*[A-Z][^\n]{0,80}")


@dataclass
class _Section:
    heading: str
    page: int | None = None
    line: int | None = None
    lines: list[str] = field(default_factory=list)
    box: tuple[float, float, float, float] | None = None
    scan: bool = False
    sure: float = 1.0
    rows: list[Found] = field(default_factory=list)  # of the tables below its text

    def add(self, text: str, page: int | None = None, box: tuple[float, float, float, float] | None = None) -> None:
        self.lines.append(text)
        if box and page == self.page and self.box:  # the box is the section's part of the page it starts on
            a, b = self.box, box
            self.box = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


class TextReader:
    @property
    def version(self) -> str:
        return "2, with scans" if scan.can_read() else "2"  # so that scans are read once the extra is there

    def read(self, content: bytes, media: str, names: Names) -> Read:
        if opened(content):
            return _word(content, names)
        problems: list[str] = []
        pages = 0
        if media == "application/pdf":
            sections, pages, problems = _pdf(content, names)
        elif media.startswith("image/"):
            sections, pages, problems = _pictures(content, names)
        elif media == "text/csv":
            raise CannotRead("it is a table: the rows reader takes CSV")
        elif media.startswith("text/"):
            try:
                sections = _plain(content.decode("utf-8-sig"), markdown=media == "text/markdown")
            except UnicodeDecodeError as e:
                raise CannotRead("the file isn't text in UTF-8") from e
        else:
            raise CannotRead(f"the text reader takes Markdown, plain text, Word, PDF and pictures, not {media}")
        facts = []
        for s in sections:
            body = "\n".join(s.lines).strip()
            if body:
                spot = Spot(page=s.page, line=s.line, heading=s.heading or None, box=s.box, picture=s.scan)
                facts.append(Found("passage", body, spot, names.said(f"{s.heading}\n{body}"), {"heading": s.heading}, s.sure))
            facts += s.rows
        return Read(facts, pages, problems)


def _word(content: bytes, names: Names) -> Read:
    parts, problems = read_word(content)
    facts = []
    for p in parts:
        if not p.rows:
            text = f"{p.heading}\n{p.text}"
            facts.append(Found("passage", p.text, Spot(heading=p.heading or None), names.said(text), {"heading": p.heading}))
            continue
        head = p.rows[0]
        for n, row in enumerate(p.rows[1:], 1):
            told = {c: v for c, v in zip(head, row, strict=False) if v}
            text = "; ".join(f"{c}: {v}" for c, v in told.items())
            if text:
                facts.append(Found("table_row", text, Spot(heading=p.heading or None, row=str(n)), names.said(text), told))
    return Read(facts, problems=problems)


def _plain(text: str, markdown: bool) -> list[_Section]:
    out, fenced = [_Section("", line=1)], False
    for n, line in enumerate(text.splitlines(), 1):
        if markdown and line.lstrip().startswith("```"):
            fenced = not fenced
        m = MARKDOWN.match(line) if markdown and not fenced else None
        if m or (not markdown and NUMBERED.match(line)):
            out.append(_Section(m[1] if m else line.strip(), line=n))
        else:
            out[-1].add(line)
    return out


def _pictures(content: bytes, names: Names) -> tuple[list[_Section], int, list[str]]:
    if not scan.can_read():
        raise CannotRead(scan.MISSING.format(1))
    out, problems = [_Section("", page=1, scan=True)], []
    lines = {n: scan.parts(scan.rows(im), names.whole) for n, im in enumerate(scan.pictures(content), 1)}
    for n in lines:
        problems += _scanned(lines, n, out, names)
    return out, len(lines), problems


def _scanned(lines: dict[int, list[Any]], page: int, out: list[_Section], names: Names) -> list[str]:
    """Put a recognized page's lines into sections, going on from the page before. Returns what to say about it."""
    size = median([p.tall for x in lines[page] if isinstance(x, list) for p in x] or [0.0])
    if not out[-1].scan:
        out.append(_Section("", page=page, scan=True))
    for n, x in enumerate(lines[page]):
        if isinstance(x, scan.Table):
            out[-1].rows += scan.table_facts(x, page, out[-1].heading, names)
            continue
        text, box = _text(x), scan.around(x)
        edge = not 0.12 < x[0].down < 0.88
        if edge and len(lines) > 1 and all(any(_like(text, o) for o in others) for others in lines.values()):
            continue  # the same line on every page is a header or a footer
        if len(x) == 1 and _stands_out(lines[page], n, text, size):
            out.append(_Section(text, page=page, box=box, scan=True, sure=x[0].sure))
            continue
        if out[-1].box is None:
            out[-1].page, out[-1].box = page, box
        out[-1].sure = min(out[-1].sure, *(p.sure for p in x))
        out[-1].add(text, page, box)
    return scan.told(lines[page], page)


def _stands_out(lines: list[Any], n: int, text: str, size: float) -> bool:
    """Whether a recognized line is a heading: larger, numbered, or with more room above it than below."""
    if len(text) > 80 or text[-1:] in ".;:," or not (text[0].isupper() or text[0].isdigit()):
        return False
    if lines[n][0].tall > size * 1.2 or UNDOTTED.fullmatch(text):
        return True
    if not 0 < n < len(lines) - 1:
        return False
    above, below = (x.rows[-1][0] or x.head if isinstance(x, scan.Table) else x for x in (lines[n - 1], lines[n + 1]))
    if isinstance(lines[n + 1], scan.Table):
        below = lines[n + 1].head
    here = lines[n][0]
    before, after = here.down - above[0].down, below[0].down - here.down
    return bool(before > 1.5 * after and before > 1.8 * here.tall and re.match(r"[A-Z]", text))


def _text(line: list[scan.Piece]) -> str:
    return " ".join(p.text for p in line)


def _like(text: str, other: Any) -> bool:
    return isinstance(other, list) and re.sub(r"\d+", "#", _text(other)) == re.sub(r"\d+", "#", text)


@dataclass
class _Line:
    text: str
    box: tuple[float, float, float, float]
    place: tuple[int, str]  # what a header or a footer has the same on every page
    sizes: Counter[float]  # how many letters it has of each size
    bold: bool


@dataclass
class _Page:
    number: int
    picture: bool
    lines: list[_Line]


def _lines(p: Any) -> list[_Line]:
    out = []
    for ln in p.extract_text_lines(return_chars=True):
        box = (ln["x0"] / p.width, ln["top"] / p.height, ln["x1"] / p.width, ln["bottom"] / p.height)
        place = (round(ln["top"]), re.sub(r"\d+", "#", ln["text"]))
        bold = all("bold" in c["fontname"].lower() for c in ln["chars"] if c["text"].strip())
        out.append(_Line(ln["text"].strip(), box, place, Counter(c["size"] for c in ln["chars"]), bold))
    return out


def _middle(sizes: Counter[float]) -> float:
    """The median size of the letters."""
    return median(sizes.elements()) if sizes else 0


def _pdf(content: bytes, names: Names) -> tuple[list[_Section], int, list[str]]:
    try:
        pdf = pdfplumber.open(io.BytesIO(content))
    except Exception as e:  # pdfminer raises many kinds for a file that is broken
        raise CannotRead(f"the file doesn't open as a PDF ({type(e).__name__})") from e
    with pdf:
        pages: list[_Page] = []
        problems, scans, coarse = [], {}, {}
        for p in pdf.pages:  # one at a time, and only what is needed of it is kept: a page has thousands of letters
            pages.append(page := _Page(p.page_number, scan.is_picture(p), _lines(p)))
            if page.lines or not p.images:
                problems += [BESIDE.format(p.page_number)] if page.lines and page.picture else []
            elif not scan.can_read():
                problems.append(scan.MISSING.format(p.page_number))
            else:
                picture, coarse[p.page_number] = scan.of_page(p)
                scans[p.page_number] = scan.parts(scan.rows(picture), names.whole)
            p.close()
        size = _middle(sum((ln.sizes for page in pages for ln in page.lines), Counter()))
        margins = Counter(ln.place for page in pages for ln in page.lines)
        out: list[_Section] = [_Section("", page=1)]
        for page in pages:
            if page.number in scans:
                rough = coarse[page.number]
                problems += [*_scanned(scans, page.number, out, names), *([rough] if rough else [])]
            elif page.lines and page.picture != out[-1].scan:
                out.append(_Section("", page=page.number, scan=not out[-1].scan))
            for ln in page.lines:
                if len(pages) > 1 and margins[ln.place] == len(pages):
                    continue  # the same line on every page is a header or a footer
                text, box, letters = ln.text, ln.box, _middle(ln.sizes)
                if letters < size * 0.9 and not 0.07 < box[1] < 0.93:
                    continue  # small print in the margin
                larger = letters > size * 1.12
                if larger or (ln.bold and NUMBERED.match(text)):
                    out.append(_Section(text, page=page.number, box=box, scan=out[-1].scan))
                else:
                    if out[-1].box is None:
                        out[-1].page, out[-1].box = page.number, box
                    out[-1].add(text, page.number, box)
        return out, len(pages), problems
