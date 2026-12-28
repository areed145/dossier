"""The ``text`` reader: a procedure or a manual, as its sections. Markdown, plain text, Word, and a PDF that has its
text in it.

Each section is one fact, a ``passage``, with its heading and its page, or its line in a text file. A page that is a picture is
said to be one, and not guessed at.
"""

from __future__ import annotations

import io
import re
from collections import Counter
from dataclasses import dataclass, field
from statistics import median
from typing import Any

import pdfplumber

from .models import Spot
from .office import opened
from .readers import CannotRead, Found, Names, Read
from .word import read_word

MARKDOWN = re.compile(r"^#{1,6}\s+(.*?)\s*#*$")
NUMBERED = re.compile(r"^\d+(?:\.\d+)*\.?\s+[A-Z][^\n]{0,80}$")
SCAN = "page {} is a picture with no text in it: reading it needs a model"


@dataclass
class _Section:
    heading: str
    page: int | None = None
    line: int | None = None
    lines: list[str] = field(default_factory=list)
    box: tuple[float, float, float, float] | None = None

    def add(self, text: str, page: int | None = None, box: tuple[float, float, float, float] | None = None) -> None:
        self.lines.append(text)
        if box and page == self.page and self.box:  # the box is the section's part of the page it starts on
            a, b = self.box, box
            self.box = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))


class TextReader:
    version = "1"

    def read(self, content: bytes, media: str, names: Names) -> Read:
        if opened(content):
            return _word(content, names)
        problems: list[str] = []
        pages = 0
        if media == "application/pdf":
            sections, pages, problems = _pdf(content)
        elif media == "text/csv":
            raise CannotRead("it is a table: the rows reader takes CSV")
        elif media.startswith("text/"):
            try:
                sections = _plain(content.decode("utf-8-sig"), markdown=media == "text/markdown")
            except UnicodeDecodeError as e:
                raise CannotRead("the file isn't text in UTF-8") from e
        else:
            raise CannotRead(f"the text reader takes Markdown, plain text, Word and PDF, not {media}")
        facts = []
        for s in sections:
            body = "\n".join(s.lines).strip()
            if not body:
                continue
            spot = Spot(page=s.page, line=s.line, heading=s.heading or None, box=s.box)
            facts.append(Found("passage", body, spot, names.said(f"{s.heading}\n{body}"), {"heading": s.heading}))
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


def _pdf(content: bytes) -> tuple[list[_Section], int, list[str]]:
    try:
        pdf = pdfplumber.open(io.BytesIO(content))
    except Exception as e:  # pdfminer raises many kinds for a file that is broken
        raise CannotRead(f"the file doesn't open as a PDF ({type(e).__name__})") from e
    with pdf:
        pages: list[tuple[Any, list[dict[str, Any]]]] = [(p, p.extract_text_lines(return_chars=True)) for p in pdf.pages]
        problems = [SCAN.format(p.page_number) for p, lines in pages if not lines and p.images]
        size = median([c["size"] for _, lines in pages for ln in lines for c in ln["chars"]] or [0])
        margins = Counter((round(ln["top"]), re.sub(r"\d+", "#", ln["text"])) for _, lines in pages for ln in lines)
        out: list[_Section] = [_Section("", page=1)]
        for page, lines in pages:
            for ln in lines:
                if len(pages) > 1 and margins[round(ln["top"]), re.sub(r"\d+", "#", ln["text"])] == len(pages):
                    continue  # the same line on every page is a header or a footer
                text = ln["text"].strip()
                box = (ln["x0"] / page.width, ln["top"] / page.height, ln["x1"] / page.width, ln["bottom"] / page.height)
                letters = median(c["size"] for c in ln["chars"])
                if letters < size * 0.9 and not 0.07 < box[1] < 0.93:
                    continue  # small print in the margin
                larger = letters > size * 1.12
                bold = all("bold" in c["fontname"].lower() for c in ln["chars"] if c["text"].strip())
                if larger or (bold and NUMBERED.match(text)):
                    out.append(_Section(text, page=page.page_number, box=box))
                else:
                    if out[-1].box is None:
                        out[-1].page, out[-1].box = page.page_number, box
                    out[-1].add(text, page.page_number, box)
        return out, len(pages), problems
