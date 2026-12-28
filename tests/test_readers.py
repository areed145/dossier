"""What each reader copies down from a file, and what it says it could not read."""

from __future__ import annotations

import io
import json
from importlib.resources import files

import pytest
from PIL import Image
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen.canvas import Canvas

from dossier.demo import sample_setup
from dossier.readers import CannotRead, Names, build_reader
from dossier.rows import RowsReader
from dossier.text import TextReader

SETUP = sample_setup()
NAMES = Names(SETUP.names.patterns)
SAMPLE = files("dossier").joinpath("sample")


def drawing():
    content = SAMPLE.joinpath("drawings/NF-PID-003.pdf").read_bytes()
    return build_reader(SETUP.sources[0].documents[0].reader).read(content, "application/pdf", NAMES)


def pdf(draw) -> bytes:
    out = io.BytesIO()
    c = Canvas(out, pagesize=(600, 800))
    draw(c)
    c.save()
    return out.getvalue()


def test_a_drawing_gives_what_it_joins_and_through_which_valve():
    joins = {f.text for f in drawing().facts if f.kind == "connection"}
    assert {
        "NCS to W-101 through FCV-101",
        "SCS to W-104 through XV-210",
        "W-103 to SWD",
        "SWD to SWD PUMP through XV-301",
    } <= joins
    assert not any("W-109" in j for j in joins)  # drawn, and joined to nothing


def test_a_drawing_gives_its_table_and_notes_with_their_place():
    facts = drawing().facts
    [trip] = [f for f in facts if f.kind == "table_row" and "LT-301" in f.text]
    assert trip.data["TRIP"] == "95" and trip.spot.page == 1 and trip.spot.box
    left, top, right, bottom = trip.spot.box
    assert 0 < left < right < 1 and 0 < top < bottom < 1
    assert any(f.kind == "note" and "LT-301" in f.text for f in facts)


def test_a_procedure_gives_its_sections():
    content = SAMPLE.joinpath("procedures/NF-OP-012 Restart the disposal pump.pdf").read_bytes()
    read = TextReader().read(content, "application/pdf", NAMES)
    assert len(read.facts) == 5 and all(f.spot.heading and f.spot.page and f.spot.box for f in read.facts)


def test_markdown_sections_have_their_line_and_code_is_no_heading():
    text = b"before\n\n## Steps\nShut W-101.\n```\n# not a heading\n```\n## Empty\n"
    facts = TextReader().read(text, "text/markdown", NAMES).facts
    assert [(f.spot.heading, f.spot.line) for f in facts] == [(None, 1), ("Steps", 3)]
    assert [s.text for s in facts[1].names] == ["W-101"] and "# not a heading" in facts[1].text


def test_plain_text_sections_are_numbered():
    facts = TextReader().read(b"1. Purpose\nTo stop.\n2. Steps\nStop it.\n", "text/plain", NAMES).facts
    assert [f.spot.heading for f in facts] == ["1. Purpose", "2. Steps"]


def test_a_scanned_page_is_said_to_be_one():
    picture = ImageReader(Image.new("RGB", (60, 80), "white"))
    content = pdf(lambda c: c.drawImage(picture, 0, 0, 600, 800))
    read = TextReader().read(content, "application/pdf", NAMES)
    assert read.facts == [] and "page 1 is a picture" in read.problems[0]


def test_the_same_line_on_every_page_is_left_out():
    def draw(c: Canvas) -> None:
        for n in (1, 2, 3):
            c.drawString(50, 780, f"Plant manual, page {n}")
            c.drawString(50, 400, f"Body {'abc'[n - 1]}")
            c.showPage()

    [fact] = TextReader().read(pdf(draw), "application/pdf", NAMES).facts
    assert fact.text == "Body a\nBody b\nBody c"


@pytest.mark.parametrize(
    ("content", "media"), [(b"not a pdf", "application/pdf"), (b"\xff\xfe\x00", "text/plain"), (b"", "image/png")]
)
def test_a_file_that_is_no_document_says_why(content, media):
    with pytest.raises(CannotRead):
        TextReader().read(content, media, NAMES)


def test_rows_have_their_key_and_need_it():
    rows = [{"no": 1, "on": "W-101", "said": "near W-102"}, {"no": 2, "on": None, "said": ""}]
    one, two = RowsReader(["no"], ["on"]).read(json.dumps(rows).encode(), "application/json", NAMES).facts
    assert (one.spot.row, [s.text for s in one.names]) == ("1", ["W-101", "W-102"]) and two.text == "no: 2"
    for reader, why in ((RowsReader(["id"]), "no column id"), (RowsReader(["x"]), "two rows")):
        with pytest.raises(CannotRead, match=why):
            reader.read(json.dumps([{"x": 1}, {"x": 1}]).encode(), "application/json", NAMES)


def test_a_name_stands_on_its_own():
    assert [s.text for s in NAMES.said("W-101, SW-102, W-1033 and W-104.")] == ["W-101", "W-104"]


def test_a_reader_needs_a_type_that_is_there():
    with pytest.raises(ValueError, match="needs a type"):
        build_reader({})
    with pytest.raises(LookupError, match="installed: drawing, map, rows, text"):
        build_reader({"type": "guess"})
