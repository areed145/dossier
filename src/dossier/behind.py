"""A scan with its text behind the picture, as some scanners make them: recognized once where there is memory for it.

Recognizing a large sheet takes 2.7 GB, and reading the text behind one a few hundred megabytes at most.
"""

from __future__ import annotations

import ctypes
import io
import unicodedata
from collections.abc import Iterator
from typing import Any

import pdfplumber
import pypdfium2 as pdfium  # type: ignore[import-untyped, unused-ignore]
import pypdfium2.raw as raw  # type: ignore[import-untyped, unused-ignore]
from PIL import Image

from . import scan
from .readers import CannotRead

INVISIBLE = 3  # PDF's text rendering mode for letters that aren't drawn

APART = 0.15  # of a letter's height, left free on each side: recognized boxes touch where the words don't


def searchable(content: bytes) -> bytes:
    """A PDF of the same pictures, with what was recognized on each behind it."""
    if not scan.can_read():
        raise CannotRead(scan.MISSING.format(1))
    out = pdfium.PdfDocument.new()
    font = raw.FPDFText_LoadStandardFont(out, b"Helvetica")
    for picture in _pages(content):
        wide, high = (x * 72 / scan.DPI for x in picture.size)
        page = out.new_page(wide, high)
        image = pdfium.PdfImage.new(out)
        image.set_bitmap(pdfium.PdfBitmap.from_pil(picture if picture.mode == "L" else picture.convert("RGB")))
        image.set_matrix(pdfium.PdfMatrix().scale(wide, high))
        page.insert_obj(image)
        for line in scan.rows(picture):
            for piece in line:
                _write(out, page, font, piece, wide, high)
        page.gen_content()
    to = io.BytesIO()
    out.save(to)
    return to.getvalue()


def _pages(content: bytes) -> Iterator[Image.Image]:
    if not content.startswith(b"%PDF"):
        for picture in scan.pictures(content):
            yield picture.convert("L") if _is_gray(picture) else picture
        return
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        for page in pdf.pages:
            if page.chars:
                raise CannotRead(f"page {page.page_number} has text already")
            yield scan.of_page(page)[0]


def _is_gray(picture: Image.Image) -> bool:
    colors = picture.getcolors(256)  # None when there are more
    return colors is not None and all(len(set(c)) == 1 for _, c in colors if isinstance(c, tuple))


def _plain(text: str) -> str:
    """The text in letters that the font has: one without its accent rather than another letter, and ``?`` for the rest."""
    out = ""
    for ch in text:
        bare = ch if ch.isascii() or ch.encode("cp1252", "ignore") else unicodedata.normalize("NFKD", ch)[0]
        out += bare if bare.encode("cp1252", "ignore") else "?"
    return out


def _write(out: Any, page: Any, font: Any, piece: scan.Piece, wide: float, high: float) -> None:
    """One piece's letters, as wide and as tall as they are on the picture. What stands on its side goes from the top down."""
    x0, x1 = piece.box[0] * wide, piece.box[2] * wide
    low, top = high - piece.box[3] * high, high - piece.box[1] * high
    side = len(piece.text) > 2 and top - low > 1.5 * (x1 - x0)
    tall, long = (x1 - x0, top - low) if side else (top - low, x1 - x0)
    apart = min(APART * tall, 0.1 * long)
    long -= 2 * apart
    handle = raw.FPDFPageObj_CreateTextObj(out, font, tall)
    letters = (_plain(piece.text) + "\0").encode("utf-16-le")
    raw.FPDFText_SetText(handle, ctypes.cast(ctypes.create_string_buffer(letters), raw.FPDF_WIDESTRING))
    raw.FPDFTextObj_SetTextRenderMode(handle, INVISIBLE)
    left, foot, right, head = (ctypes.c_float() for _ in range(4))
    raw.FPDFPageObj_GetBounds(handle, left, foot, right, head)
    stretch = pdfium.PdfMatrix().scale(long / max(right.value - left.value, 0.01), 1)
    text = pdfium.PdfObject(handle, pdf=out)
    # a letter's foot is a fifth of its height above the line's lowest point
    text.set_matrix(
        stretch.rotate(90).translate(x0 + 0.2 * tall, top - apart) if side else stretch.translate(x0 + apart, low + 0.2 * tall)
    )
    page.insert_obj(text)
