"""Excel, CSV and Word files, made here as those programs write them."""

from __future__ import annotations

import io
from datetime import date, datetime
from importlib.resources import files

import docx
import openpyxl
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from dossier.demo import sample_setup
from dossier.models import Setup
from dossier.readers import CannotRead, Names, build_reader

NAMES = Names(sample_setup().names.patterns)
EXCEL = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def book(**sheets) -> bytes:
    b = openpyxl.Workbook()
    b.remove(b.active)
    for name, rows in sheets.items():
        s = b.create_sheet(name)
        for r in rows:
            s.append(r)
    out = io.BytesIO()
    b.save(out)
    return out.getvalue()


def rows(content: bytes, **options):
    return build_reader({"type": "rows"} | options).read(content, EXCEL, NAMES)


def text(content: bytes, media: str = "application/octet-stream"):
    return build_reader({"type": "text"}).read(content, media, NAMES)


# -- Excel -------------------------------------------------------------------------------------------------------------
PERMITS = [
    ["Northfield permits"],
    [],
    ["Permit", "Well", "Until", "Rate", "Remark"],
    ["P-1", "W-101", datetime(2027, 3, 1), 12.0, "with SWD"],
    [],
    ["P-2", "W-102", date(2027, 4, 1), 7.5, None],
    [None, None, None, "19.5", None],
]


def test_a_sheet_below_its_title():
    got = rows(book(Permits=PERMITS), key=["Permit"], names=["Well"])
    one, two = got.facts
    assert one.text == "Permit: P-1; Well: W-101; Until: 2027-03-01; Rate: 12; Remark: with SWD"
    assert one.spot.said() == "“Permits”, row P-1" and [n.text for n in one.names] == ["W-101", "SWD"]
    assert two.data["Rate"] == 7.5 and got.problems == ["Permits: row 7 left out, with no Permit"]


def test_a_sheet_without_a_key_goes_by_row_numbers():
    got = rows(book(A=[["Well", "Well", None], ["W-101", "W-102", "W-103"]]))
    [f] = got.facts
    assert f.data == {"Well": "W-101", "Well (2)": "W-102", "column C": "W-103"} and f.spot.row == "2"


def test_the_sheets_that_are_not_read_are_told():
    two = book(A=[["Well"], ["W-101"]], B=[["Well"], ["W-102"]])
    assert "only the sheet A is read, and not B" in rows(two).problems[0]
    assert [f.spot.heading for f in rows(two, sheet=["A", "B"]).facts] == ["A", "B"]
    with pytest.raises(CannotRead, match="no sheet C: it has A, B"):
        rows(two, sheet="C")


def test_a_formula_that_was_never_worked_out_is_told():
    got = rows(book(A=[["Well", "Sum"], ["W-101", "=1+1"]]))
    assert got.facts[0].data == {"Well": "W-101", "Sum": None} and "the formula in B2 has no value" in got.problems[0]


@pytest.mark.parametrize(
    ("content", "why"),
    [
        (book(A=PERMITS + [["P-1", "W-103"]]), "two rows have the key P-1"),
        (book(A=[["Other"], ["x"]]), "A: no row has the columns Permit"),
        (book(A=[]), "A: it is empty"),
        (b"\xd0\xcf\x11\xe0 and more", "before 2007, or has a password"),
        (b"PK\x03\x04 cut off", "damaged"),
    ],
)
def test_a_workbook_that_can_not_be_read_says_why(content, why):
    with pytest.raises(CannotRead, match=why):
        rows(content, key=["Permit"])


def test_another_kind_of_office_file_is_no_workbook():
    with pytest.raises(CannotRead, match="doesn't open as an Excel file"):
        rows(document(lambda d: d.add_paragraph("x")))


# -- CSV ---------------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("d", [",", ";", "\t", "|"])
def test_csv_with_any_delimiter(d):
    content = f'Well{d}Note\nW-101{d}"one{d} two\nlines"\nW-102{d}\n'.encode("utf-8-sig")
    one, two = rows(content, key=["Well"], names=["Well"]).facts
    assert one.data == {"Well": "W-101", "Note": f"one{d} two\nlines"} and two.text == "Well: W-102"


def test_csv_that_is_not_utf_8():
    got = rows("Well;Temp\nW-101;40 °C\n".encode("cp1252"))
    assert got.facts[0].data["Temp"] == "40 °C" and "Windows text" in got.problems[0]
    assert rows("Well\tTemp\nW-101\t40 °C\n".encode("utf-16")).facts[0].data["Temp"] == "40 °C"


def test_csv_for_the_wrong_reader_and_a_wrong_delimiter():
    with pytest.raises(CannotRead, match="the rows reader takes CSV"):
        text(b"a,b\n", "text/csv")
    with pytest.raises(ValueError, match="one character"):
        build_reader({"type": "rows", "delimiter": "::"})


async def test_a_list_in_a_folder_is_matched_like_a_table(svc, tmp_path):
    (tmp_path / "documents" / "permits.xlsx").write_bytes(book(Permits=PERMITS))
    rule = {"match": "*.xlsx", "type": "permit", "reader": {"type": "rows", "key": ["Permit"], "names": ["Well"]}}
    source = {"name": "lists", "type": "folder", "at": "northfield", "documents": [rule]}
    svc.set_up("northfield", Setup.model_validate(sample_setup().stored() | {"sources": [source]}), "test")
    await svc.look()
    [f] = svc.facts(entity="lt-W-101")[0]
    assert f.cite == "permits, version 1, “Permits”, row P-1"


# -- Word --------------------------------------------------------------------------------------------------------------
def document(make) -> bytes:
    d = docx.Document()
    make(d)
    out = io.BytesIO()
    d.save(out)
    return out.getvalue()


def restyle(p, ilvl: int, num: int) -> None:
    p._p.get_or_add_pPr().append(parse_xml(f'<w:numPr {nsdecls("w")}><w:ilvl w:val="{ilvl}"/><w:numId w:val="{num}"/></w:numPr>'))


def test_the_same_procedure_in_word_and_in_pdf_says_the_same():
    pdf = text(
        files("dossier").joinpath("sample/procedures/NF-OP-012 Restart the disposal pump.pdf").read_bytes(), "application/pdf"
    )

    def same(d):
        for f in pdf.facts:
            if f.spot.heading:
                d.add_heading(f.spot.heading, 1)
            for line in f.text.splitlines():
                d.add_paragraph(line)

    got = text(document(same))
    assert [(f.spot.heading, f.text, f.names) for f in got.facts] == [(f.spot.heading, f.text, f.names) for f in pdf.facts]


def test_steps_have_the_number_that_word_shows():
    def make(d):
        lists = d.part.numbering_part.element
        level = '<w:lvl w:ilvl="{}"><w:start w:val="1"/><w:numFmt w:val="{}"/><w:lvlText w:val="{}"/></w:lvl>'
        levels = level.format(0, "decimal", "%1.") + level.format(1, "lowerLetter", "%1%2)") + level.format(2, "upperRoman", "%3")
        lists.insert(0, parse_xml(f'<w:abstractNum {nsdecls("w")} w:abstractNumId="90">{levels}</w:abstractNum>'))
        again = '<w:lvlOverride w:ilvl="0"><w:startOverride w:val="1"/></w:lvlOverride>'
        for num, more in ((90, ""), (91, again)):
            lists.append(parse_xml(f'<w:num {nsdecls("w")} w:numId="{num}"><w:abstractNumId w:val="90"/>{more}</w:num>'))
        for said, ilvl, num in (
            ("Stop", 0, 90),
            ("Drain", 0, 90),
            ("low", 1, 90),
            ("high", 1, 90),
            ("deep", 2, 90),
            ("Start", 0, 90),
            ("Anew", 0, 91),
            ("On", 0, 90),
            ("On", 0, 91),
        ):
            restyle(d.add_paragraph(said), ilvl, num)
        d.add_paragraph("Look", style="List Bullet")

    [f] = text(document(make)).facts
    assert f.text.splitlines() == [
        "1. Stop",
        "2. Drain",
        "2a) low",
        "2b) high",
        "I deep",
        "3. Start",
        "1. Anew",
        "2. On",
        "3. On",
        "- Look",
    ]


def test_a_list_of_a_list_style_has_that_style_s_numbers():
    def make(d):
        lists = d.part.numbering_part.element
        level = '<w:lvl w:ilvl="0"><w:start w:val="4"/><w:numFmt w:val="upperLetter"/><w:lvlText w:val="Step %1"/></w:lvl>'
        for own, what in ((90, f'<w:styleLink w:val="Steps"/>{level}'), (91, '<w:numStyleLink w:val="Steps"/>')):
            lists.insert(0, parse_xml(f'<w:abstractNum {nsdecls("w")} w:abstractNumId="{own}">{what}</w:abstractNum>'))
        lists.append(parse_xml(f'<w:num {nsdecls("w")} w:numId="91"><w:abstractNumId w:val="91"/></w:num>'))
        restyle(d.add_paragraph("Stop"), 0, 91)

    assert text(document(make)).facts[0].text == "Step D Stop"


def test_tables_are_rows_and_a_box_is_text():
    def make(d):
        d.add_heading("Limits", 2)
        t = d.add_table(3, 3)
        for r, row in enumerate([("Tag", "Of", "Trip"), ("LT-301", "SWD", "95"), ("", "", "")]):
            for c, said in enumerate(row):
                t.cell(r, c).text = said
        t.cell(1, 0).merge(t.cell(2, 0))
        t.cell(2, 2).text = "90"
        d.add_table(1, 1).cell(0, 0).text = "WARNING: gas at W-101"

    one, two, warning = text(document(make)).facts
    assert (one.kind, one.text, one.spot.said()) == ("table_row", "Tag: LT-301; Of: SWD; Trip: 95", "“Limits”, row 1")
    assert [n.text for n in one.names] == ["SWD"] and two.data == {"Tag": "LT-301", "Trip": "90"}
    assert (warning.kind, warning.text) == ("passage", "WARNING: gas at W-101")


def test_changes_fields_boxes_and_pictures():
    def make(d):
        body = d.element.body
        run = "<w:r><w:t>{}</w:t></w:r>"
        gone = '<w:del w:id="1"><w:r><w:delText>two</w:delText></w:r></w:del>'
        new = f'<w:ins w:id="2">{run.format("three")}</w:ins>'
        body.insert(0, parse_xml(f'<w:p {nsdecls("w")}><w:r><w:t xml:space="preserve">Open valve </w:t></w:r>{gone}{new}</w:p>'))
        body.insert(
            1, parse_xml(f"<w:sdt {nsdecls('w')}><w:sdtContent><w:p>{run.format('By: Sam')}</w:p></w:sdtContent></w:sdt>")
        )
        box = f"<w:pict><w:txbxContent><w:p>{run.format('Mind the gas')}</w:p></w:txbxContent></w:pict>"
        newer = f'<mc:Choice Requires="wps">{box}</mc:Choice><mc:Fallback>{box}</mc:Fallback>'
        mc = "http://schemas.openxmlformats.org/markup-compatibility/2006"
        both = f'<mc:AlternateContent xmlns:mc="{mc}">{newer}</mc:AlternateContent>'
        body.insert(2, parse_xml(f"<w:p {nsdecls('w')}><w:r>{both}</w:r></w:p>"))
        body.insert(3, parse_xml(f'<w:p {nsdecls("w")}><w:r><w:pict/><w:sym w:char="F0B3"/><w:t>9</w:t></w:r></w:p>'))

    got = text(document(make))
    assert got.facts[0].text == "Open valve three\nBy: Sam\n\nMind the gas\n□9"
    assert [p.split(",")[0] for p in got.problems] == [
        "it has changes that nobody has accepted yet",
        "1 picture in it not read",
        "it has symbols of a font of their own",
    ]


def test_an_office_file_that_is_no_document():
    with pytest.raises(CannotRead, match="isn't a Word document"):
        text(book(A=[["x"]]))
    with pytest.raises(CannotRead, match="before 2007"):
        text(b"\xd0\xcf\x11\xe0")
