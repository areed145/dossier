"""Scans, made here of the sample documents: turned a little, blurred, speckled and saved as JPEG in a PDF."""

from __future__ import annotations

import io
from importlib.resources import files

import numpy as np
import pdfplumber
import pytest
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from dossier import scan
from dossier.behind import _plain, searchable
from dossier.cli import main
from dossier.demo import sample_setup
from dossier.models import Setup
from dossier.readers import CannotRead, Names, build_reader

NAMES = Names(sample_setup().names.patterns)
DRAWING = {"type": "drawing", "through": [r"(FCV|XV)-\d+"], "instruments": [r"[LP]T-\d+"]}
SAMPLE = files("dossier").joinpath("sample")
PROCEDURE = SAMPLE.joinpath("procedures/NF-OP-012 Restart the disposal pump.pdf").read_bytes()
SHEET = SAMPLE.joinpath("drawings/NF-PID-003.pdf").read_bytes()


def scanned(content: bytes, turn: float = 0.8, dpi: int = 200) -> Image.Image:
    with pdfplumber.open(io.BytesIO(content)) as pdf:
        page = pdf.pages[0].to_image(resolution=dpi).original.convert("L")
    page = page.rotate(turn, Image.Resampling.BICUBIC, expand=turn >= 90, fillcolor=255).filter(ImageFilter.GaussianBlur(0.7))
    speckled = np.asarray(page).astype(float) * 0.9 + np.random.default_rng(1).normal(0, 8, (page.height, page.width))
    return Image.fromarray(speckled.clip(0, 255).astype("uint8"))


def as_file(*pages: Image.Image, kind: str = "PDF", dpi: int = 200) -> bytes:
    out = io.BytesIO()
    more = {"save_all": True, "append_images": pages[1:]} if len(pages) > 1 else {}
    pages[0].save(out, kind, resolution=dpi, **more)
    return out.getvalue()


def read(spec, content: bytes, media: str = "application/pdf"):
    return build_reader(spec).read(content, media, NAMES)


def test_a_scanned_procedure_has_the_sections_and_names_of_the_original():
    want, got = read({"type": "text"}, PROCEDURE), read({"type": "text"}, as_file(scanned(PROCEDURE)))
    names = {f.spot.heading: {n.text for n in f.names} for f in want.facts if f.spot.heading}
    assert {f.spot.heading: {n.text for n in f.names} for f in got.facts if f.spot.heading} == names
    assert all(f.spot.picture for f in got.facts) and got.facts[1].spot.said().endswith("read from a picture")
    assert "its text was recognized" in got.problems[0]


@pytest.mark.parametrize("turn", [90, 180, 270])
def test_a_page_on_its_side_is_read_and_its_boxes_are_where_the_text_is(turn):
    top = scanned(PROCEDURE, 0).crop((0, 0, 1654, 700))
    upright, turned = scan.rows(top), scan.rows(top.rotate(turn, expand=True))
    assert [p.text for r in turned for p in r][:4] == [p.text for r in upright for p in r][:4]
    x0, y0, x1, y1 = upright[2][0].box
    where = {90: (y0, 1 - x1, y1, 1 - x0), 180: (1 - x1, 1 - y1, 1 - x0, 1 - y0), 270: (1 - y1, x0, 1 - y0, x1)}[turn]
    assert turned[2][0].box == pytest.approx(where, abs=0.02)


def test_a_scanned_drawing_has_its_tags_and_tables_and_says_that_it_has_no_connections():
    want, got = read(DRAWING, SHEET), read(DRAWING, as_file(scanned(SHEET)))
    tags = {f.text: f for f in got.facts if f.kind == "tag"}
    assert sorted(tags) == sorted({f.text for f in want.facts if f.kind == "tag"})
    assert tags["LT-301"].data == {"part": "instrument"} and tags["LT-301"].spot.picture
    assert [f.data for f in got.facts if f.kind == "table_row"] == [f.data for f in want.facts if f.kind == "table_row"]
    assert not any(f.kind == "connection" for f in got.facts) and any("no connections" in p for p in got.problems)


def test_a_scan_recognized_once_says_the_same_where_nothing_can_be_recognized(monkeypatch, tmp_path):
    picture, to = tmp_path / "sheet.png", tmp_path / "sheet.pdf"
    picture.write_bytes(as_file(scanned(SHEET), kind="PNG"))
    want = read(DRAWING, picture.read_bytes(), "image/png")
    main(["recognize", str(picture), str(to)])
    monkeypatch.setattr(scan, "can_read", lambda: False)
    got = read(DRAWING, to.read_bytes())

    def said(r):
        return sorted((f.kind, f.text, sorted(n.text for n in f.names)) for f in r.facts)

    assert said(got) == said(want) and all(f.spot.picture for f in got.facts)
    assert "text behind it" in got.problems[0] and any("no connections" in p for p in got.problems)
    for f in want.facts:
        assert any(g.text == f.text and g.spot.box == pytest.approx(f.spot.box, abs=0.005) for g in got.facts), f.text
    with pytest.raises(CannotRead, match="needs the extra"):
        searchable(picture.read_bytes())


def test_what_has_text_already_is_not_recognized_and_a_letter_the_font_lacks_is_no_other_letter():
    with pytest.raises(CannotRead, match="has text already"):
        searchable(SHEET)
    assert _plain("LIFT \u0120AS 4\u00b0 \u4ed3") == "LIFT GAS 4\u00b0 ?"


def test_words_behind_a_scan_without_spaces_between_them_are_put_together():
    """Some programs place each word by itself."""
    paper, out = Canvas(to := io.BytesIO(), pagesize=(600, 300)), ImageReader(Image.new("L", (600, 300), 255))
    paper.drawImage(out, 0, 0, 600, 300)
    for x, word in ((50, "SHUT"), (86, "IT"), (102, "FIRST"), (200, "W-101")):
        paper.drawString(x, 200, word)
    paper.save()
    got = read(DRAWING, to.getvalue())
    assert [(f.kind, f.text) for f in got.facts] == [("tag", "W-101"), ("note", "SHUT IT FIRST")]


def test_a_drawing_made_over_a_picture_is_still_a_drawing():
    paper = Canvas(to := io.BytesIO(), pagesize=(600, 300))
    paper.drawImage(ImageReader(Image.new("L", (600, 300), 255)), 0, 0, 600, 300)
    for x, tag in ((50, "W-101"), (400, "W-102")):
        paper.rect(x, 180, 80, 40)
        paper.drawString(x + 10, 195, tag)
    paper.line(130, 200, 400, 200)
    paper.save()
    got = read(DRAWING, to.getvalue())
    assert [f.text for f in got.facts if f.kind == "connection"] == ["W-101 and W-102"] and not got.problems


def test_a_large_sheet_is_read_in_tiles_and_a_text_across_two_of_them_once():
    said = "The pump of well W-101 and the tank SWD are shut in here"
    sheet = Image.new("L", (scan.SIDE + 1200, 1000), 255)
    font = ImageFont.load_default(28)
    ImageDraw.Draw(sheet).text((scan.SIDE - 420, 300), said, 0, font)
    ImageDraw.Draw(sheet).text((60, 600), "W-102", 0, font)
    assert [[p.text for p in r] for r in scan.rows(sheet)] == [[said], ["W-102"]]


def test_a_table_with_an_empty_cell_is_told():
    sheet, font = Image.new("L", (1200, 500), 255), ImageFont.load_default(28)
    for r, row in enumerate([("STEP", "CURRENT", "UNIT"), ("", "2.8", "Ampere"), ("Three", "4.1", "Ampere")]):
        for c, said in enumerate(row):
            ImageDraw.Draw(sheet).text((100 + 300 * c, 100 + 60 * r), said, 0, font)
    got = read(DRAWING, as_file(sheet, kind="PNG"), "image/png")
    assert [f.data for f in got.facts if f.kind == "table_row"][0] == {"CURRENT": "2.8", "UNIT": "Ampere"}
    assert "in which nothing was recognized: 1." in got.problems[1]


def test_pictures_and_a_fax_of_two_pages():
    page = scanned(PROCEDURE)
    assert read({"type": "text"}, as_file(page, kind="PNG"), "image/png").pages == 1
    fax = read({"type": "text"}, as_file(page, page.copy(), kind="TIFF"), "image/tiff")
    assert fax.pages == 2 and {f.spot.page for f in fax.facts} == {1, 2}
    blank = read({"type": "text"}, as_file(Image.new("L", (800, 600), 255), kind="PNG"), "image/png")
    assert blank.facts == [] and "no text that could be recognized" in blank.problems[0]
    with pytest.raises(CannotRead, match="doesn't open"):
        read({"type": "text"}, b"no picture", "image/png")


def test_a_coarse_scan_is_told():
    got = read({"type": "text"}, as_file(scanned(PROCEDURE, dpi=100), dpi=100))
    assert "scanned at about 100 dots per inch" in got.problems[1]


@pytest.mark.parametrize("spec", [{"type": "text"}, DRAWING])
def test_without_the_extra_a_scan_says_what_it_needs(spec, monkeypatch):
    before = build_reader(spec).version
    monkeypatch.setattr(scan, "can_read", lambda: False)
    got = read(spec, as_file(scanned(PROCEDURE)))
    assert got.facts == [] and "needs the extra ops-dossier[scan]" in got.problems[0]
    assert build_reader(spec).version != before  # so it is read once the extra is there
    with pytest.raises(CannotRead, match="needs the extra"):
        read(spec, as_file(scanned(PROCEDURE), kind="PNG"), "image/png")


async def test_a_scan_in_a_folder_is_matched_marked_and_shown(svc, tmp_path):
    (tmp_path / "documents" / "old.png").write_bytes(as_file(scanned(PROCEDURE), kind="PNG"))
    rule = {"match": "*.png", "type": "procedure", "reader": {"type": "text"}}
    source = {"name": "scans", "type": "folder", "at": "northfield", "documents": [rule]}
    svc.set_up("northfield", Setup.model_validate(sample_setup().stored() | {"sources": [source]}), "test")
    await svc.look()
    f = svc.facts(entity="lt-SWD-P")[0][0]
    assert f.cite == "old, version 1, page 1, “1 When to use this”, read from a picture"
    assert svc.picture(f.version_id, 1).startswith(b"\x89PNG")
