"""The ``drawing`` reader: a schematic drawn by a program and saved as a PDF, such as a P&ID or a one-line diagram.

The text and the lines of such a drawing are in the file exactly, so nothing is guessed and no model is asked. It reads:

- each **tag**, with its box on the sheet. A tag in a bubble on two lines (``LT`` over ``301``) is one tag;
- each **connection**: a line from one symbol to another, in the direction of its arrow, with the valves it runs through and the
  instruments on it. Where three or more symbols share a line, it goes from each without an arrow to each with one. A shared line
  that has no arrow is reported and not guessed at;
- each row of a **table**, by its headings, and each **note**.

What a tag looks like comes from the site's setup, and which ones are valves or instruments from the reader's options. A scanned
drawing has its tags, tables and notes recognized, and no connections: its lines are only a picture.
"""

from __future__ import annotations

import io
import math
import re
from dataclasses import dataclass, field
from typing import Any

import pdfplumber

from . import scan
from .models import Spot, _patterns
from .readers import CannotRead, Found, Names, Read, Said

Box = tuple[float, float, float, float]  # left, top, right, bottom, in points
Point = tuple[float, float]

TOUCH = 4.0  # how near a line's end has to be to a symbol, in points
JOIN = 1.5  # how near two lines have to be to be one
ARROW = 12.0  # an arrow's head is smaller than this
SMALLEST = 8.0  # and a symbol larger than this
NEAR = 24.0  # a tag beside its symbol is no farther off than this
NOTE = 12  # a note has at least this many characters
UNJOINED = "page {} is a picture, so its lines weren't followed: it has no connections here"


def _union(boxes: list[Box]) -> Box:
    return min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)


def _within(p: Point, b: Box, by: float = 0.0) -> bool:
    return b[0] - by <= p[0] <= b[2] + by and b[1] - by <= p[1] <= b[3] + by


def _middle(b: Box) -> Point:
    return (b[0] + b[2]) / 2, (b[1] + b[3]) / 2


def _gap(a: Box, b: Box) -> float:
    """How far apart two boxes are; 0 when they touch."""
    return math.hypot(max(a[0] - b[2], b[0] - a[2], 0), max(a[1] - b[3], b[1] - a[3], 0))


def _off(p: Point, a: Point, b: Point) -> float:
    """How far a point is from the piece of line between two others."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    along = ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / ((dx * dx + dy * dy) or 1)
    along = min(1.0, max(0.0, along))
    return math.hypot(p[0] - a[0] - along * dx, p[1] - a[1] - along * dy)


@dataclass
class _Phrase:
    """Words that stand together on one line."""

    words: list[dict[str, Any]]

    @property
    def text(self) -> str:
        return " ".join(w["text"] for w in self.words)

    def box(self, start: int = 0, end: int | None = None) -> Box:
        """The box of the words that a part of the text falls on."""
        at, boxes = 0, []
        for w in self.words:
            if at < (end if end is not None else len(self.text)) and at + len(w["text"]) > start:
                boxes.append((w["x0"], w["top"], w["x1"], w["bottom"]))
            at += len(w["text"]) + 1
        return _union(boxes)


@dataclass
class _Symbol:
    """A shape with its tag, or a tag that stands alone."""

    tag: str
    box: Box
    tag_box: Box
    through: bool = False
    instrument: bool = False


@dataclass
class _Line:
    """Pieces of line that join, so what touches one of them touches all."""

    pieces: list[tuple[Point, Point]]
    dashed: bool
    ends: list[tuple[_Symbol, bool]] = field(default_factory=list)  # with whether an arrow points at it
    label: str | None = None

    @property
    def box(self) -> Box:
        return _union([(min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])) for a, b in self.pieces])


class DrawingReader:
    @property
    def version(self) -> str:
        return "3, with scans" if scan.can_read() else "3"  # so that scans are read once the extra is there

    def __init__(
        self, through: list[str] | None = None, instruments: list[str] | None = None, lines: list[str] | None = None
    ) -> None:
        """``through`` are the tags a line runs through, such as valves and breakers, ``instruments`` those that only measure it,
        and ``lines`` what a line's own number looks like."""
        self.through, self.instruments, self.lines = (_any(p) for p in (through, instruments, lines))

    def read(self, content: bytes, media: str, names: Names) -> Read:
        if media != "application/pdf":
            if not media.startswith("image/"):
                raise CannotRead(f"the drawing reader takes PDF and pictures, not {media}")
            return self._pictures(content, names)
        try:
            pdf = pdfplumber.open(io.BytesIO(content))
        except Exception as e:  # pdfminer raises many kinds for a file that is broken
            raise CannotRead(f"the file doesn't open as a PDF ({type(e).__name__})") from e
        out = Read([])
        with pdf:
            for page in pdf.pages:
                out.pages += 1
                size = (float(page.width), float(page.height))
                if page.chars and scan.is_picture(page) and not (page.lines or page.curves):  # and not drawn over a picture
                    self._scanned(scan.behind(page), page.page_number, size, names, out, scan.BESIDE)
                elif page.chars:
                    self._page(page, names, out)
                elif not page.images:
                    out.problems.append(f"page {page.page_number} has no text")
                elif not scan.can_read():
                    out.problems.append(scan.MISSING.format(page.page_number))
                else:
                    picture, coarse = scan.of_page(page)
                    self._scanned(scan.rows(picture), page.page_number, size, names, out)
                    out.problems += [coarse] if coarse else []
                page.close()  # a page's letters take megabytes
        return out

    def _pictures(self, content: bytes, names: Names) -> Read:
        if not scan.can_read():
            raise CannotRead(scan.MISSING.format(1))
        out = Read([])
        for n, im in enumerate(scan.pictures(content), 1):
            out.pages = n
            self._scanned(scan.rows(im), n, (im.width * 72 / scan.DPI, im.height * 72 / scan.DPI), names, out)
        return out

    def _scanned(
        self, rows: list[list[scan.Piece]], number: int, size: tuple[float, float], names: Names, out: Read, how: str = scan.READ
    ) -> None:
        """What was recognized on a picture of a sheet: its tags, tables and notes. ``how`` says who recognized it."""

        def known(text: str) -> bool:
            return names.whole(text) or any(p and p.fullmatch(text) for p in (self.through, self.instruments))

        lines = scan.parts(rows, known)
        out.problems += [*scan.told(lines, number, how), *([UNJOINED.format(number)] if lines else [])]
        rest = [p for x in lines if isinstance(x, list) for p in x]
        tags = [([p], p.text) for p in rest if known(p.text)]
        for a in rest:  # a bubble with its tag on two lines
            for b in rest:
                under = 0 < b.down - a.down < 2 * a.tall and abs(_middle(a.box)[0] - _middle(b.box)[0]) < a.box[2] - a.box[0]
                if under and known(tag := f"{a.text}-{b.text}"):
                    tags.append(([a, b], tag))
        for pieces, tag in tags:
            spot = Spot(page=number, box=scan.around(pieces), picture=True)
            part = self._part(self._symbol(tag, spot.box or (0, 0, 0, 0), (0, 0, 0, 0)))
            out.facts.append(Found("tag", tag, spot, [Said(tag)], part, min(p.sure for p in pieces)))
        for x in lines:
            if isinstance(x, scan.Table):
                out.facts += scan.table_facts(x, number, None, names)
        used = {id(p) for pieces, _ in tags for p in pieces}
        w, h = size
        phrases = [
            _Phrase([{"text": p.text, "x0": p.box[0] * w, "top": p.box[1] * h, "x1": p.box[2] * w, "bottom": p.box[3] * h}])
            for p in rest
            if id(p) not in used
        ]
        sure = {p.text: p.sure for p in rest}
        for text, box in _notes(phrases):
            at = Spot(page=number, box=(box[0] / w, box[1] / h, box[2] / w, box[3] / h), picture=True)
            out.facts.append(Found("note", text, at, names.said(text), confidence=sure.get(text, min(sure.values()))))

    def _page(self, page: Any, names: Names, out: Read) -> None:
        def spot(b: Box) -> Spot:
            w, h = float(page.width), float(page.height)
            return Spot(page=page.page_number, box=(b[0] / w, b[1] / h, b[2] / w, b[3] / h))

        tables = [t for t in page.find_tables() if _is_table(t.extract())]
        inside = [t.bbox for t in tables]
        shapes, arrows, pieces = _shapes(page, inside)
        phrases = [p for p in _phrases(page) if not any(_within(_middle(p.box()), b) for b in inside)]
        symbols, notes = self._symbols(phrases, shapes, names)
        lines = _joined(pieces, symbols)
        self._labels(lines, notes)
        for s in symbols:
            out.facts.append(Found("tag", s.tag, spot(s.tag_box), [Said(s.tag)], self._part(s)))
        self._connections(lines, symbols, arrows, spot, out, page.page_number)
        for t in tables:
            head, *rows = t.extract()
            for cells, row in zip(rows, t.rows[1:], strict=True):
                data = {_flat(h) or f"column {n}": _flat(c) for n, (h, c) in enumerate(zip(head, cells, strict=True), 1)}
                text = "; ".join(f"{k}: {v}" for k, v in data.items() if v)
                if text:
                    out.facts.append(Found("table_row", text, spot(row.bbox), names.said(" ".join(data.values())), data))
        for text, box in _notes(notes):
            out.facts.append(Found("note", text, spot(box), names.said(text)))

    @staticmethod
    def _part(s: _Symbol) -> dict[str, Any]:
        return {"part": "in the line"} if s.through else {"part": "instrument"} if s.instrument else {}

    def _symbols(self, phrases: list[_Phrase], shapes: list[Box], names: Names) -> tuple[list[_Symbol], list[_Phrase]]:
        """The tags with the shape each belongs to, and the phrases that have none."""

        def known(text: str) -> bool:
            return names.whole(text) or any(p and p.fullmatch(text) for p in (self.through, self.instruments))

        tags: list[tuple[str, Box]] = []
        rest: list[_Phrase] = []
        for p in phrases:
            if known(p.text):
                tags.append((p.text, p.box()))
            else:
                rest.append(p)
        for shape in shapes:  # a bubble with its tag on two lines
            two = sorted((p for p in rest if _within(_middle(p.box()), shape)), key=lambda p: p.box()[1])
            if len(two) == 2 and known(tag := f"{two[0].text}-{two[1].text}"):
                tags.append((tag, _union([p.box() for p in two])))
                rest = [p for p in rest if p not in two]
        left: list[_Phrase] = []
        for p in rest:  # a tag with its description beside it, in one shape
            hits = [(a, b, t) for a, b, t in names.spans(p.text)]
            if len(hits) == 1 and hits[0][0] == 0 and any(_within(_middle(p.box()), s) for s in shapes):
                tags.append((hits[0][2], p.box(hits[0][0], hits[0][1])))
            else:
                left.append(p)
        symbols, free = [], sorted(shapes, key=lambda b: (b[2] - b[0]) * (b[3] - b[1]))
        beside = []
        for tag, box in tags:
            if shape := next((s for s in free if _within(_middle(box), s)), None):  # type: ignore[assignment]
                free.remove(shape)
                symbols.append(self._symbol(tag, shape, box))
            else:
                beside.append((tag, box))
        for tag, box in beside:
            near = min(free, key=lambda s: _gap(box, s), default=None)
            if near and _gap(box, near) <= NEAR:
                free.remove(near)
                symbols.append(self._symbol(tag, near, box))
            else:
                symbols.append(self._symbol(tag, box, box))
        return symbols, left

    def _symbol(self, tag: str, shape: Box, box: Box) -> _Symbol:
        return _Symbol(
            tag,
            shape,
            box,
            bool(self.through and self.through.fullmatch(tag)),
            bool(self.instruments and self.instruments.fullmatch(tag)),
        )

    def _labels(self, lines: list[_Line], notes: list[_Phrase]) -> None:
        """A line's own number, beside it, isn't a note."""
        for p in list(notes):
            if self.lines and self.lines.fullmatch(p.text) and lines:
                box = p.box()
                mid = _middle(box)
                near = min(lines, key=lambda ln: min(_off(mid, a, b) for a, b in ln.pieces))
                if min(_off(mid, a, b) for a, b in near.pieces) <= NEAR:
                    near.label = p.text
                    notes.remove(p)

    def _connections(
        self, lines: list[_Line], symbols: list[_Symbol], arrows: list[Box], spot: Any, out: Read, page: int
    ) -> None:
        for ln in lines:
            for s in symbols:
                for p in _tips(ln):
                    head = next((a for a in arrows if _within(p, a, JOIN)), None)
                    if _within(p, s.box, TOUCH) or (head and _gap(head, s.box) <= TOUCH):
                        ln.ends.append((s, head is not None and _gap(head, s.box) <= TOUCH))
                        break
        for run in _runs(lines):
            ends: dict[int, tuple[_Symbol, bool]] = {}
            for s, arrow in (e for ln in run for e in ln.ends):
                ends[id(s)] = (s, arrow or ends.get(id(s), (s, False))[1])
            main = [(s, a) for s, a in ends.values() if not (s.through or s.instrument)]
            if len(main) < 2:
                continue
            measured = [s.tag for s, _ in ends.values() if s.instrument]
            data: dict[str, Any] = {"instruments": measured} if measured else {}
            if label := next((ln.label for ln in run if ln.label), None):
                data["line"] = label
            if run[0].dashed:
                data["dashed"] = True
            starts, stops = [s for s, a in main if not a], [s for s, a in main if a]
            if not stops and len(main) > 2 or not starts:
                tags = ", ".join(sorted(s.tag for s, _ in main))
                out.problems.append(f"page {page}: one line joins {tags}, and its arrows don't say which way")
                continue
            if not stops:  # two things joined by a line with no arrow
                starts, stops, data["arrow"] = [main[0][0]], [main[1][0]], False
            box = _union([ln.box for ln in run])
            for a in starts:
                for b in stops:
                    valves = _between(run, a, b)
                    way = f" through {', '.join(valves)}" if valves else ""
                    text = f"{a.tag} {'to' if data.get('arrow', True) else 'and'} {b.tag}{way}"
                    more = {"through": valves} if valves else {}
                    out.facts.append(
                        Found("connection", text, spot(box), [Said(a.tag, "start"), Said(b.tag, "end")], data | more)
                    )


def _between(run: list[_Line], a: _Symbol, b: _Symbol) -> list[str]:
    """The valves on the shortest way from one symbol to another."""
    ways: list[tuple[_Line, list[str]]] = [(ln, []) for ln in run if any(s is a for s, _ in ln.ends)]
    seen = {id(ln) for ln, _ in ways}
    for ln, valves in ways:  # it grows as it goes
        if any(s is b for s, _ in ln.ends):
            return valves
        for valve in (s for s, _ in ln.ends if s.through):
            for other in run:
                if id(other) not in seen and any(s is valve for s, _ in other.ends):
                    seen.add(id(other))
                    ways.append((other, [*valves, valve.tag]))
    return []


def _any(patterns: list[str] | None) -> re.Pattern[str] | None:
    return re.compile("|".join(f"(?:{p})" for p in _patterns(patterns))) if patterns else None


def _flat(cell: str | None) -> str:
    return " ".join((cell or "").split())


def _is_table(rows: list[list[str | None]]) -> bool:
    """A grid with text in it, and not two vessels that happen to stand side by side."""
    if len(rows) < 2 or len(rows[0]) < 2:
        return False
    return all(_flat(c) for c in rows[0]) and sum(bool(_flat(c)) for r in rows for c in r) >= 0.6 * len(rows) * len(rows[0])


def _shapes(page: Any, inside: list[Box]) -> tuple[list[Box], list[Box], list[tuple[Point, Point, bool]]]:
    """A page's symbols, its arrows, and its pieces of line with whether each is dashed. Tables aside."""
    shapes: list[Box] = []
    arrows: list[Box] = []
    pieces: list[tuple[Point, Point, bool]] = []
    whole = float(page.width) * float(page.height)
    for o in [*page.rects, *page.curves, *page.lines]:
        box: Box = (o["x0"], o["top"], o["x1"], o["bottom"])
        if any(_within(_middle(box), b, JOIN) for b in inside):
            continue
        pts: list[Point] = [(float(x), float(y)) for x, y in o["pts"]]
        closed = len(pts) > 2 and (o["object_type"] == "rect" or math.dist(pts[0], pts[-1]) < 0.5)
        wide, high = box[2] - box[0], box[3] - box[1]
        if closed and o["fill"] and max(wide, high) <= ARROW:
            arrows.append(box)
        elif closed and min(wide, high) >= SMALLEST:
            if wide * high < 0.5 * whole:  # larger than that, it is the sheet's border
                shapes.append(box)
        elif not closed:
            dashed = bool(o.get("dash") and o["dash"][0])
            pieces += [(a, b, dashed) for a, b in zip(pts, pts[1:], strict=False) if math.dist(a, b) > 0.5]
    return shapes, arrows, pieces


def _phrases(page: Any) -> list[_Phrase]:
    """The page's words, those that stand together as one."""
    out: list[_Phrase] = []
    for w in sorted(page.extract_words(x_tolerance=1.5), key=lambda w: (round(w["bottom"]), w["x0"])):
        last = out[-1].words[-1] if out else None
        if last and abs(last["bottom"] - w["bottom"]) < 2 and 0 <= w["x0"] - last["x1"] < 0.6 * (w["bottom"] - w["top"]):
            out[-1].words.append(w)
        else:
            out.append(_Phrase([w]))
    return out


def _joined(pieces: list[tuple[Point, Point, bool]], symbols: list[_Symbol]) -> list[_Line]:
    """Pieces that meet, put together. Two that only cross don't meet."""
    kept = [p for p in pieces if not any(_within(p[0], s.box, -1) and _within(p[1], s.box, -1) for s in symbols)]
    group = list(range(len(kept)))

    def find(i: int) -> int:
        while group[i] != i:
            i = group[i]
        return i

    for i, (a, b, d) in enumerate(kept):
        for j, (x, y, e) in enumerate(kept[:i]):
            if d == e and min(_off(a, x, y), _off(b, x, y), _off(x, a, b), _off(y, a, b)) <= JOIN:
                group[find(i)] = find(j)
    lines: dict[int, _Line] = {}
    for i, (a, b, d) in enumerate(kept):
        lines.setdefault(find(i), _Line([], d)).pieces.append((a, b))
    return list(lines.values())


def _tips(ln: _Line) -> list[Point]:
    """The ends of a line that no other of its pieces goes on from."""
    points = [p for piece in ln.pieces for p in piece]
    return [
        p for n, p in enumerate(points) if not any(n // 2 != m and _off(p, a, b) <= JOIN for m, (a, b) in enumerate(ln.pieces))
    ]


def _runs(lines: list[_Line]) -> list[list[_Line]]:
    """The lines that a valve joins into one, each with the others it goes on as."""
    runs: list[list[_Line]] = []
    for ln in lines:
        valves = {id(s) for s, _ in ln.ends if s.through}
        met = [r for r in runs if r[0].dashed == ln.dashed and valves & {id(s) for x in r for s, _ in x.ends if s.through}]
        runs = [r for r in runs if r not in met] + [[ln, *(x for r in met for x in r)]]
    return runs


def _notes(phrases: list[_Phrase]) -> list[tuple[str, Box]]:
    """Notes, with one that goes on over several lines put together."""
    out: list[tuple[str, Box]] = []
    for p in sorted(phrases, key=lambda p: (round(p.box()[0] / 40), p.box()[1])):
        text, box = p.text, p.box()
        if out and not re.match(r"\d+\.\s", text):
            before, b = out[-1]
            high = box[3] - box[1]
            if re.match(r"\d+\.\s", before) and 0 <= box[1] - b[3] < high and box[0] - b[0] < 3 * high:
                out[-1] = (f"{before} {text}", _union([b, box]))
                continue
        out.append((text, box))
    return [(t, b) for t, b in out if len(t) >= NOTE]
