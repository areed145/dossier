"""Excel and CSV files, made here as those programs write them."""

from __future__ import annotations

import io
from datetime import date, datetime

import openpyxl
import pytest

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
