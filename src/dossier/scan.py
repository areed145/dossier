"""Text in a picture: a scanned page, or a photo of one. Recognized on this computer by RapidOCR, whose models come with it.

It costs nothing and asks nobody outside. It is an extra, ``ops-dossier[scan]``, because it is large. It reads print, and says a
letter wrong now and then with no less trust in it, so whatever comes from here is marked as read from a picture.
"""

from __future__ import annotations

import io
import math
import threading
import unicodedata
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import lru_cache
from importlib.util import find_spec
from statistics import mean, median
from typing import Any

import pdfplumber
from PIL import Image, ImageOps, ImageSequence

from .models import Spot
from .readers import CannotRead, Found, Names

DPI = 200
SIDE = 2400  # pixels read at once: a page of A4, and a larger sheet in tiles
OVERLAP = 200
LARGEST = 80_000_000  # pixels of a sheet: A0 at the resolution above has 62 million
SHOWN = 130  # dots per inch of a page to look at
MOST_SHOWN = 30_000_000  # its pixels: an A0 sheet has 28 million
COARSE = 140  # dots per inch below which names are often missed
MISSING = "page {} is a picture: reading it needs the extra ops-dossier[scan]"
READ = "page {} is a picture, and its text was recognized: look at the page before you rely on a name or a number"
EMPTY = "page {}: rows of tables with a cell in which nothing was recognized: {}. A digit that stands alone can be missed"
BESIDE = "page {} is a picture with text behind it, which another program recognized: look at the page before you rely on it"
NOTHING = "page {} is a picture with no text that could be recognized"

Box = tuple[float, float, float, float]
_one = threading.Lock()  # it takes several hundred megabytes, so one page at a time


@dataclass
class Piece:
    """Words that stand together on a line, with their box as shares of the page, and how sure the recognition is of them."""

    text: str
    box: Box
    sure: float
    tall: float  # its letters, as a share of the page's height
    down: float  # how far down the page its middle is, once the page is upright


@dataclass
class Table:
    """A row of names with rows of text under them. The recognition sees no lines, so it goes by what stands below what."""

    head: list[Piece]
    rows: list[list[list[Piece]]]  # of each row, the pieces in each column


def can_read() -> bool:
    return find_spec("rapidocr") is not None and find_spec("onnxruntime") is not None


@lru_cache(1)
def _engine() -> Any:
    from rapidocr import RapidOCR  # type: ignore[import-not-found, unused-ignore]

    few = {"EngineConfig.onnxruntime.intra_op_num_threads": 2}  # the other pieces run on this computer too
    return RapidOCR(params={"Global.max_side_len": SIDE, "Global.use_cls": False, "Global.log_level": "error"} | few)


def is_picture(page: Any) -> bool:
    """Whether a page of a PDF is a scan: one picture covers most of it. Some scanners put text behind it."""
    whole = float(page.width) * float(page.height)
    return any((i["x1"] - i["x0"]) * (i["bottom"] - i["top"]) > 0.7 * whole for i in page.images)


def of_page(page: Any) -> tuple[Image.Image, str | None]:
    """A page of a PDF as a picture, and what is wrong with it."""
    dpi = _dots(page, DPI, LARGEST)
    own = [i["srcsize"][0] / max(i["x1"] - i["x0"], 1) * 72 for i in page.images]
    coarse = f"page {page.page_number} was scanned at about {max(own):.0f} dots per inch: names are often missed below {COARSE}"
    return page.to_image(resolution=dpi).original, coarse if own and max(own) < COARSE else None


def _dots(page: Any, wanted: float, most: int) -> float:
    """Dots per inch for a page, fewer than wanted where it would have more than ``most`` pixels."""
    return min(wanted, math.sqrt(most / max(float(page.width) * float(page.height), 1)) * 72)


def pictures(content: bytes, only: int | None = None) -> Iterator[Image.Image]:
    """The pages of a picture file, one at a time: a small file can have many large ones. A fax can have several."""
    try:
        with Image.open(io.BytesIO(content)) as im:
            for n, f in enumerate(ImageSequence.Iterator(im), 1):
                if only not in (None, n):
                    continue
                if f.width * f.height > LARGEST:
                    raise CannotRead(f"page {n} has {f.width * f.height:,} pixels, and at most {LARGEST:,} are read")
                yield ImageOps.exif_transpose(f).convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        raise CannotRead(f"the picture doesn't open ({type(e).__name__})") from e


def shown(content: bytes, media: str, page: int) -> bytes:
    """One page as a PNG, to look at."""
    out = io.BytesIO()
    if media != "application/pdf":
        im = next(pictures(content, only=page))
        im.thumbnail((2000, 2000))
        im.save(out, format="PNG")
        return out.getvalue()
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        p = pdf.pages[page - 1]
        p.to_image(resolution=_dots(p, SHOWN, MOST_SHOWN)).original.save(out, format="PNG")
    return out.getvalue()


def rows(page: Image.Image) -> list[list[Piece]]:
    """The page's text from the top, each line in pieces from the left. It is turned upright first, where that reads better."""
    page = page.convert("RGB")
    with _one:
        best, turned = _tiles(page), 0
        if _worth(best) < 0.9 or _lies(best):
            for turn in (90, 180, 270):
                other = _tiles(page.rotate(turn, expand=True))
                if not _lies(other) and (_lies(best) or _worth(other) > _worth(best)):
                    best, turned = other, turn
    wide, high = page.size if turned in (0, 180) else page.size[::-1]
    lean = median([math.atan2(q[1][1] - q[0][1], q[1][0] - q[0][0]) for q, _, _ in best if _long(q)] or [0.0])
    found = []
    for q, text, sure in best:
        middle, tall = _level(q, lean)
        text = " ".join(unicodedata.normalize("NFKC", text).split())
        if text:
            xs, ys = [p[0] / wide for p in q], [p[1] / high for p in q]
            box = _back((min(xs), min(ys), max(xs), max(ys)), turned)
            found.append((min(xs), Piece(text, box, sure, tall / high, middle / high)))
    return _in_lines(found)


def behind(page: Any) -> list[list[Piece]]:
    """The text that another program recognized on a PDF's page and put behind its picture, as ``rows`` gives it."""
    wide, high = float(page.width), float(page.height)
    # with spaces in it, the text says by itself which words stand together
    spaced = any(c["text"] == " " for c in page.chars)
    found: list[tuple[float, Piece]] = []
    last: dict[str, Any] | None = None
    for w in page.extract_words(x_tolerance=1.5, use_text_flow=True, keep_blank_chars=spaced):
        text, box = w["text"].strip(), (w["x0"] / wide, w["top"] / high, w["x1"] / wide, w["bottom"] / high)
        if not text:
            continue
        tall = w["bottom"] - w["top"] if w["upright"] else w["x1"] - w["x0"]
        piece = Piece(text, box, 1.0, tall / high, (box[1] + box[3]) / 2)
        beside = last and last["upright"] and w["upright"] and abs(last["bottom"] - w["bottom"]) < 0.3 * tall
        if last and beside and not spaced and 0 <= w["x0"] - last["x1"] < 0.6 * tall:
            left, before = found[-1]
            found[-1] = (left, Piece(f"{before.text} {text}", around([before, piece]), 1.0, before.tall, before.down))
        else:
            found.append((box[0], piece))
        last = w
    return _in_lines(found)


def _in_lines(found: list[tuple[float, Piece]]) -> list[list[Piece]]:
    """Pieces, each with where it begins on the upright page, put into lines from the top."""
    lines: list[list[tuple[float, Piece]]] = []
    for left, piece in sorted(found, key=lambda x: x[1].down):
        if lines and piece.down - mean(p.down for _, p in lines[-1]) < 0.5 * min(piece.tall, lines[-1][-1][1].tall):
            lines[-1].append((left, piece))
        else:
            lines.append([(left, piece)])
    return [[p for _, p in sorted(line, key=lambda x: x[0])] for line in lines]


def parts(lines: list[list[Piece]], tag: Callable[[str], bool]) -> list[list[Piece] | Table]:
    """A page's lines, with each table in place of the lines it takes up. A ``tag`` names a thing, and never a column."""
    found: dict[int, list[Table]] = {}
    left = [list(line) for line in lines]
    for n, line in enumerate(left):
        for head in _heads(line, tag):
            wide = (head[0].box[0], head[-1].box[2] + head[-1].tall)
            table, low = Table(head, []), head[0].box[3]
            for below in left[n + 1 :]:
                mine = [p for p in below if p.box[2] > wide[0] - p.tall and (p.box[0] < wide[1])]
                if not mine:
                    continue
                if mine[0].box[1] - low > 2.5 * head[0].tall:
                    break
                cells: list[list[Piece]] = [[] for _ in head]
                for p in mine:
                    cells[max(range(len(head)), key=lambda c: _under(p, head, c))].append(p)
                filled = sum(bool(c) for c in cells)
                if any(len(c) > 1 for c in cells) or any(_under(p, head, c) < 0 for c, ps in enumerate(cells) for p in ps):
                    break
                if filled < 0.6 * len(head):
                    if not table.rows or cells[0]:
                        break
                    for c, ps in enumerate(cells):  # a cell that goes on
                        table.rows[-1][c] += ps
                else:
                    table.rows.append(cells)
                low = max(p.box[3] for p in mine)
                below[:] = [p for p in below if not any(p is m for m in mine)]
            if table.rows:
                found.setdefault(n, []).append(table)
                line[:] = [p for p in line if not any(p is h for h in head)]
    return [x for n, line in enumerate(left) for x in ([line] if line else []) + found.get(n, [])]


def told(lines: list[list[Piece] | Table], page: int, read: str = READ) -> list[str]:
    """What a person has to know about a page that was recognized."""
    if not lines:
        return [NOTHING.format(page)]
    empty = sum(not all(row) for t in lines if isinstance(t, Table) for row in t.rows)
    return [read.format(page), *([EMPTY.format(page, empty)] if empty else [])]


def around(pieces: Iterable[Piece]) -> Box:
    left, top, right, low = zip(*(p.box for p in pieces), strict=True)
    return min(left), min(top), max(right), max(low)


def table_facts(t: Table, page: int, heading: str | None, names: Names) -> Iterator[Found]:
    for row in t.rows:
        data = {h.text: " ".join(p.text for p in cell) for h, cell in zip(t.head, row, strict=True) if cell}
        pieces = [p for cell in row for p in cell]
        text = "; ".join(f"{k}: {v}" for k, v in data.items())
        spot = Spot(page=page, heading=heading or None, box=around(pieces), picture=True)
        yield Found("table_row", text, spot, names.said(text), data, min(p.sure for p in pieces))


def _heads(line: list[Piece], tag: Callable[[str], bool]) -> list[list[Piece]]:
    """What could be the names of a table's columns: three or more, each different, with no number in them."""
    out: list[list[Piece]] = [[]]
    for p in line:
        if any(ch.isdigit() for ch in p.text) or len(p.text) > 40 or tag(p.text):
            out.append([])
        else:
            out[-1].append(p)
    return [h for h in out if len(h) >= 3 and len({p.text for p in h}) == len(h)]


def _under(p: Piece, head: list[Piece], c: int) -> float:
    """How much of a piece stands in a column, which goes from its name to the next one's. Below zero when it begins outside."""
    left = head[c].box[0] - p.tall
    right = head[c + 1].box[0] if c + 1 < len(head) else 1.0
    return min(p.box[2], right) - max(p.box[0], left) if left <= p.box[0] < right else -1.0


Quad = list[tuple[float, float]]  # top left, top right, bottom right, bottom left
Seen = tuple[Quad, str, float]


def _read(im: Image.Image, dx: int = 0, dy: int = 0) -> Iterator[Seen]:
    import numpy as np

    got = _engine()(np.asarray(im)[:, :, ::-1])
    if got.txts:
        for quad, text, sure in zip(got.boxes, got.txts, got.scores, strict=True):
            yield [(float(x) + dx, float(y) + dy) for x, y in quad], text, float(sure)


def _tiles(im: Image.Image) -> list[Seen]:
    """All the text in a picture. A large one is read in tiles, and what the edge of a tile cuts is read again in one piece."""
    if max(im.size) <= SIDE:
        return list(_read(im))
    whole: list[Seen] = []
    cut: list[list[float]] = []
    for x, y in ((x, y) for y in _starts(im.height) for x in _starts(im.width)):
        right, low = min(x + SIDE, im.width), min(y + SIDE, im.height)
        for q, text, sure in _read(im.crop((x, y, right, low)), x, y):
            b = _around(q)
            near = (b[0] < x + 8 and x > 0, b[1] < y + 8 and y > 0, b[2] > right - 8 and right < im.width)
            if any(near) or (b[3] > low - 8 and low < im.height):
                cut.append(b)
            elif not any(_same(b, _around(o)) for o, _, _ in whole):
                whole.append((q, text, sure))
    for b in _together([c for c in cut if not any(_same(c, _around(o)) for o, _, _ in whole)]):
        x, y = max(int(b[0]) - 12, 0), max(int(b[1]) - 12, 0)
        for q, text, sure in _read(im.crop((x, y, min(int(b[2]) + 12, im.width), min(int(b[3]) + 12, im.height))), x, y):
            if not any(_same(_around(q), _around(o)) for o, _, _ in whole):
                whole.append((q, text, sure))
    return whole


def _starts(length: int) -> list[int]:
    return [0] if length <= SIDE else [*range(0, length - SIDE, SIDE - OVERLAP), length - SIDE]


def _together(boxes: list[list[float]]) -> list[list[float]]:
    """The pieces of one text, cut by one tile or several, as one box."""
    out: list[list[float]] = []
    for b in boxes:
        for o in [o for o in out if _overlap(o, b) > 0]:
            out.remove(o)
            b = [min(o[0], b[0]), min(o[1], b[1]), max(o[2], b[2]), max(o[3], b[3])]
        out.append(b)
    return out


def _overlap(a: list[float], b: list[float]) -> float:
    return max(0.0, min(a[2], b[2]) - max(a[0], b[0])) * max(0.0, min(a[3], b[3]) - max(a[1], b[1]))


def _same(a: list[float], b: list[float]) -> bool:
    return _overlap(a, b) > 0.5 * min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))


def _around(q: Quad) -> list[float]:
    return [min(p[0] for p in q), min(p[1] for p in q), max(p[0] for p in q), max(p[1] for p in q)]


def _long(q: Quad) -> bool:
    b = _around(q)
    return b[2] - b[0] > 3 * (b[3] - b[1])


def _level(q: Quad, lean: float) -> tuple[float, float]:
    """How far down the page a text's middle is, once the page is straight, and its height."""
    x, y = sum(p[0] for p in q) / 4, sum(p[1] for p in q) / 4
    return y * math.cos(lean) - x * math.sin(lean), math.dist(q[0], q[3])


def _worth(seen: list[Seen]) -> float:
    letters = sum(len(t) for _, t, _ in seen)
    return sum(len(t) * sure for _, t, sure in seen) / letters if letters else 0.0


def _lies(seen: list[Seen]) -> bool:
    """Whether most of the text runs up or down the page."""
    boxes = [(_around(q), len(t)) for q, t, _ in seen if len(t) > 3]
    up = sum(n for b, n in boxes if b[3] - b[1] > 1.5 * (b[2] - b[0]))
    return up > 0.5 * sum(n for _, n in boxes) if boxes else False


def _back(b: Box, turned: int) -> Box:
    """A box on the page as it came, from one on the page as it was turned, counterclockwise."""
    for _ in range(turned // 90):
        b = (1 - b[3], b[0], 1 - b[1], b[2])
    return b
