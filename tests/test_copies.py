"""What Lattice gets a copy of: a thing's maker, serial number or rating, and nothing that isn't sure."""

from __future__ import annotations

import pytest

from dossier.copies import mark
from dossier.demo import sample_setup
from dossier.models import CopyRule, Setup, Spot
from dossier.readers import Found, Names, Read

NAMES = Names(sample_setup().names.patterns)
HEAD = "Tag,Maker,Serial,Power,Unit\n"
RULE = {"thing": "Tag", "take": {"manufacturer": "Maker", "serial_number": "Serial", "power": ["Power", "Unit"]}}


def row(picture=False, **data) -> Found:
    return Found("table_row", "; ".join(data.values()), Spot(picture=picture), data=data)


def copied(rule: dict, *facts: Found) -> tuple[list[dict], list[str]]:
    read = Read(list(facts))
    mark(read, [CopyRule.model_validate(rule)], NAMES)
    return [f.copies for f in read.facts], read.problems


# -- what is copied from one document -------------------------------------------------------------------------------
def test_a_datasheet_is_about_the_thing_that_its_title_names():
    facts = [
        Found("note", "Datasheet of pump SWD-P", Spot()),
        row(ITEM="Motor", MOST="300", UNIT="hp"),
        row(ITEM="Flow", MOST="9600"),
    ]
    rule = {"title": "^Datasheet", "where": {"ITEM": "Motor"}, "take": {"power": ["MOST", "UNIT"]}}
    assert copied(rule, *facts) == ([{}, {"SWD-P": {"power": "300 hp"}}, {}], [])
    assert [n.text for n in facts[1].names] == ["SWD-P"]  # so that asking for the pump finds the row


@pytest.mark.parametrize(("title", "why"), [("Pumps SWD-P and NCS", "it names SWD-P, NCS"), ("A pump", "nothing here says it")])
def test_a_title_that_names_no_one_thing_copies_nothing(title, why):
    got, [problem] = copied({"title": "[Pp]ump", "take": {"power": "MOST"}}, Found("note", title, Spot()), row(MOST="300"))
    assert got == [{}, {}] and why in problem


def test_a_document_that_contradicts_itself_copies_neither():
    got, problems = copied(RULE, *(row(Tag="W-101", Maker="Kelso", Serial=s, Power="", Unit="hp") for s in "AB"))
    assert got == [{"W-101": {"manufacturer": "Kelso"}}, {}]
    assert problems == ["serial_number of W-101 is A and B here, so Lattice gets neither"]


def test_a_picture_is_copied_only_when_the_setup_says_so():
    f = row(Tag="W-101", Serial="8", picture=True)
    rule = {"thing": "Tag", "take": {"serial_number": "Serial"}}
    got, [problem] = copied(rule, f)
    assert got == [{}] and "picture" in problem
    assert copied(rule | {"pictures": True}, f) == ([{"W-101": {"serial_number": "8"}}], [])


def test_a_column_that_is_not_there_is_told():
    got, problems = copied({"thing": "Tag", "take": {"model": "Type"}}, row(Tag="W-101"))
    assert got == [{}] and problems == ["nothing here has Type, which the setup asks for"]
    assert copied({"thing": "Tag", "take": {"model": "Type"}}, row(ITEM="Flow")) == ([{}], [])  # no such table at all


def test_a_feature_of_a_map_has_its_properties():
    f = Found("feature", "", Spot(), data={"properties": {"Tag": "W-101", "Depth": 9}, "geometry": {}, "thing": None})
    assert copied({"thing": "Tag", "take": {"depth": "Depth"}}, f) == ([{"W-101": {"depth": 9}}], [])


@pytest.mark.parametrize(
    "wrong",
    [
        {"take": {"a": "b"}},
        {"thing": "Tag", "title": "x", "take": {"a": "b"}},
        {"thing": "Tag", "take": {}},
        {"thing": "Tag", "take": {"a": []}},
        {"thing": "Tag", "take": {"geometry": "b"}},
        {"title": "(", "take": {"a": "b"}},
    ],
)
def test_a_rule_that_makes_no_sense_is_refused(wrong):
    with pytest.raises(ValueError):
        CopyRule.model_validate(wrong)


def test_a_setup_is_kept_as_it_was_sent():
    source = {"name": "a", "type": "folder", "at": "b", "documents": [{"match": "*", "type": "list", "reader": {"type": "rows"}}]}
    source["documents"][0]["copies"] = [{"title": "^Data", "take": {"power": "MOST"}}]
    [rule] = Setup.model_validate(sample_setup().stored() | {"sources": [source]}).stored()["sources"][0]["documents"][0][
        "copies"
    ]
    assert rule == {"title": "^Data", "take": {"power": ["MOST"]}}


# -- from the document to Lattice -----------------------------------------------------------------------------------
@pytest.fixture
def lists(svc, tmp_path):
    """The site with a folder of lists; ``put`` writes one."""
    folder = tmp_path / "documents" / "lists"
    folder.mkdir()
    rule = {"match": "lists/*", "type": "equipment", "reader": {"type": "rows"}, "copies": [RULE]}
    source = {"name": "lists", "type": "folder", "at": "northfield", "documents": [rule]}
    svc.set_up("northfield", Setup.model_validate(sample_setup().stored() | {"sources": [source]}), "test")
    svc.put = lambda *rows, file="pumps": (folder / f"{file}.csv").write_text(HEAD + "\n".join(rows))
    svc.drop = lambda file="pumps": (folder / f"{file}.csv").unlink()
    return svc


def ref(name: str, file: str = "pumps") -> str:
    return f"dossier.lists:northfield/lists/lists/{file}.csv#{name}"


async def test_a_thing_gets_what_its_row_says_and_loses_it(lists, lattice):
    lists.put("W-101,Kelso,88-1,30,hp", "W-102,Kelso,,,", "W-999,Kelso,9,,")
    assert (await lists.look())["away"] == {}
    assert lattice.attributes == {  # Lattice has no W-999
        ref("W-101"): {"manufacturer": "Kelso", "serial_number": "88-1", "power": "30 hp"},
        ref("W-102"): {"manufacturer": "Kelso"},
    }
    assert lattice.records[ref("W-101")] == "lt-W-101"
    lists.put("W-101,Kelso,88-2,30,hp", "W-999,Kelso,9,,")
    await lists.look()
    assert lattice.attributes == {ref("W-101"): {"manufacturer": "Kelso", "serial_number": "88-2", "power": "30 hp"}}


async def test_only_what_changed_is_sent_so_the_rest_keeps_its_date(lists, lattice):
    lists.put("W-101,Kelso,1,,", "W-102,Kelso,2,,")
    await lists.look()
    lattice.attributes.clear()
    lists.put("W-101,Kelso,1,,", "W-102,Kelso,3,,")
    await lists.look()
    assert lattice.attributes == {ref("W-102"): {"manufacturer": "Kelso", "serial_number": "3"}}


async def test_an_unsure_name_waits_for_a_person(lists, lattice):
    lists.put("SWD PUMP,Kelso,7,,")
    await lists.look()
    assert not lattice.attributes
    [n] = lists.store.names(states=["waiting"])
    await lists.decide_name(n.id, "lt-SWD-P", "Sam")
    assert lattice.attributes == {ref("SWD PUMP"): {"manufacturer": "Kelso", "serial_number": "7"}}
    await lists.decide_name(n.id, None, "Sam")
    assert not lattice.attributes


async def test_a_list_that_is_gone_says_nothing_now(lists, lattice):
    lists.put("W-101,Kelso,1,,")
    lists.put("W-101,Kelso,2,,", file="survey")
    await lists.look()
    assert set(lattice.attributes) == {ref("W-101"), ref("W-101", "survey")}  # each keeps its own word
    lists.drop("survey")
    await lists.look()
    assert set(lattice.attributes) == {ref("W-101")}


async def test_the_way_back_to_the_fact(lists, api):
    lists.put("W-101,Kelso,1,,", "W-102,,,,")
    await lists.look()
    [f] = api.get("/api/facts", params={"copied": True}).json()["items"]
    assert f["copies"] == {"W-101": {"manufacturer": "Kelso", "serial_number": "1"}}
    assert f["cite"].startswith("pumps, version 1, row")


async def test_a_setup_that_copies_reads_again_what_was_read(lists, lattice):
    lists.put("W-101,Kelso,1,,")
    setup = lists.store.setups()["northfield"]
    bare = setup.stored()
    copies = bare["sources"][0]["documents"][0].pop("copies")
    lists.set_up("northfield", Setup.model_validate(bare), "test")
    await lists.look()
    assert not lattice.attributes
    bare["sources"][0]["documents"][0]["copies"] = copies
    lists.set_up("northfield", Setup.model_validate(bare), "test")
    assert (await lists.look())["read"] == 1 and set(lattice.attributes) == {ref("W-101")}
