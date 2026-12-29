"""The limits that a document gives, for Sigint to show beside its own."""

from __future__ import annotations

import pytest

from dossier.copies import limits
from dossier.demo import sample_setup
from dossier.models import LimitRule, Setup, Spot
from dossier.readers import Found, Names, Read

NAMES = Names(sample_setup().names.patterns)
TRIPS = {
    "thing": "SERVICE",
    "where": {"SERVICE": "Level of .*, high"},
    "reading": "level",
    "high": ["ALARM", "TRIP"],
    "unit": "UNIT",
}


def row(**data) -> Found:
    return Found("table_row", "; ".join(map(str, data.values())), Spot(), data=data)


def found(rule: dict, *facts: Found) -> tuple[list[tuple], list[str]]:
    read = Read(list(facts))
    limits(read, [LimitRule.model_validate(rule)], NAMES)
    return [tuple(x.values()) for f in read.facts for x in f.limits], read.problems


def test_a_trip_table_gives_the_limits_of_the_one_thing_its_words_name():
    level = row(TAG="LT-301", SERVICE="Level of SWD, high", ALARM="85", TRIP="95", UNIT="%")
    other = row(TAG="PT-210", SERVICE="Lift gas header, low", ALARM="900", TRIP="820", UNIT="psi")
    assert found(TRIPS, level, other) == (
        [("SWD", "level", "high", 85.0, "%", "ALARM"), ("SWD", "level", "high", 95.0, "%", "TRIP")],
        [],
    )
    assert not other.limits


def test_a_list_that_says_which_reading():
    rule = {"thing": "Tag", "reading_in": "Reading", "low": ["Low"], "high": ["High"]}
    rows = [row(Tag="W-101", Reading="casing_p", Low=900, High=""), row(Tag="W-102", Reading="", Low=1, High=2)]
    assert found(rule, *rows)[0] == [("W-101", "casing_p", "low", 900.0, None, "Low")]


@pytest.mark.parametrize(("raw", "value"), [("1,450", 1450), ("-3.5", -3.5), ("1450 psi", None), ("1,5", None), ("high", None)])
def test_only_a_number_is_a_limit(raw, value):
    got, problems = found({"thing": "Tag", "reading": "p", "high": ["High"]}, row(Tag="W-101", High=raw))
    assert [x[3] for x in got] == ([] if value is None else [value])
    assert bool(problems) == (value is None)


def test_two_values_for_one_limit_are_none():
    got, [problem] = found({"thing": "Tag", "reading": "p", "high": ["High"]}, *(row(Tag="W-101", High=v) for v in (1, 2)))
    assert not got and "is 1 and 2 here" in problem


@pytest.mark.parametrize(
    "wrong",
    [
        {"thing": "a", "high": ["b"]},
        {"thing": "a", "reading": "x", "reading_in": "y", "high": ["b"]},
        {"thing": "a", "reading": "x"},
        {"reading": "x", "high": ["b"]},
    ],
)
def test_a_rule_that_makes_no_sense_is_refused(wrong):
    with pytest.raises(ValueError):
        LimitRule.model_validate(wrong)


@pytest.fixture
def lists(svc, tmp_path):
    folder = tmp_path / "documents" / "lists"
    folder.mkdir()
    limit = {"thing": "Tag", "reading": "level", "high": ["Trip"], "unit": "Unit"}
    rule = {"match": "lists/*", "type": "settings", "reader": {"type": "rows"}, "limits": [limit]}
    source = {"name": "lists", "type": "folder", "at": "northfield", "documents": [rule]}
    svc.set_up("northfield", Setup.model_validate(sample_setup().stored() | {"sources": [source]}), "test")
    svc.put = lambda *rows: (folder / "trips.csv").write_text("Tag,Trip,Unit\n" + "\n".join(rows))
    svc.drop = lambda: (folder / "trips.csv").unlink()
    return svc


async def test_the_limits_of_known_things_are_served(lists, api, lattice):
    lists.put("SWD,95,%", "SWD PUMP,3,%", "W-999,4,%")
    await lists.look()
    [x] = api.get("/api/limits", params={"project": "field"}).json()["items"]
    assert (x["entity"], x["reading"], x["way"], x["value"], x["unit"], x["called"]) == (
        "lt-SWD",
        "level",
        "high",
        95,
        "%",
        "Trip",
    )
    assert (x["namespace"], x["site"]) == ("field", "northfield") and x["cite"].startswith("trips, version 1, row")
    assert not lattice.attributes  # Lattice would have to choose one
    lists.put("SWD,90,%", "SWD PUMP,3,%", "W-999,4,%")
    await lists.look()
    [y] = api.get("/api/limits", params={"entity": "lt-SWD"}).json()["items"]
    assert (y["id"], y["value"]) == (x["id"], 90)
    [n] = lists.store.names(states=["waiting"])
    await lists.decide_name(n.id, "lt-SWD-P", "Sam")
    assert {z.entity for z in lists.limits()} == {"lt-SWD", "lt-SWD-P"}
    assert lists.limits(project="other") == [] and lists.limits(entity="lt-W-101") == []
    lists.drop()
    await lists.look()
    [missing] = lists.missing.values()
    assert len(lists.limits()) == 2  # the only document: it could be the folder that is away
    await lists.let_go(missing.site, missing.source, "Sam")
    assert lists.limits() == []
