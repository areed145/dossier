"""From a source to facts that Lattice knows the things of, and what waits for a person on the way."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
import yaml
from jsonschema import validate

from dossier.config import Config
from dossier.lattice import LatticeRefused
from dossier.models import Setup
from dossier.service import Conflict
from dossier.sources import build_source

KINDS = {k["kind"]: k for k in yaml.safe_load((Path(__file__).parents[1] / "examples/kinds/records.yaml").read_text())["kinds"]}


def states(svc) -> dict[str, str]:
    return {n.text: n.state for n in svc.store.names()}


def name(svc, text):
    return next(n for n in svc.store.names() if n.text == text)


def join(svc, start, end):
    return next(c for c in svc.store.connections() if (c.start.text, c.end.text) == (start, end))


def write(tmp_path, text, file="procedures/note.md"):
    path = tmp_path / "documents" / file
    path.write_text(text)
    return path


async def test_every_kind_of_source_is_read_once(svc):
    assert await svc.look() == {"read": 3, "away": {}}
    assert {d.type for d in svc.store.documents()} == {"drawing", "procedure", "work order"}
    assert (await svc.look())["read"] == 0


async def test_lattice_says_which_things_the_names_are(svc):
    await svc.look()
    got = states(svc)
    assert (got["W-101"], got["SWD PUMP"], got["DISPOSAL PUMP"], got["W-109"]) == ("matched", "waiting", "waiting", "unknown")
    assert name(svc, "SWD PUMP").could_be[0].name == "northfield/SWD-P"
    facts, _ = svc.facts(entity="lt-W-104")
    assert {"connection", "tag"} <= {f.kind for f in facts} and all(
        f.cite.startswith(f"{f.cite.split(',')[0]}, version 1") for f in facts
    )


async def test_a_person_says_what_a_name_is_and_lattice_keeps_it(svc, lattice):
    await svc.look()
    n = name(svc, "SWD PUMP")
    assert join(svc, "SWD", "SWD PUMP").state == "open_end"
    done = await svc.decide_name(n.id, "lt-SWD-P", "Sam")
    assert (done.state, done.entity_name, done.by) == ("matched", "northfield/SWD-P", "Sam")
    assert "dossier.documents:northfield/documents/drawings/NF-PID-003.pdf#SWD PUMP" in lattice.records
    assert join(svc, "SWD", "SWD PUMP").state == "known"
    await svc.look()
    assert states(svc)["SWD PUMP"] == "matched"
    assert (await svc.decide_name(n.id, None, "Sam")).state == "not_a_thing"  # and it can be taken back
    assert not lattice.records and not lattice.decisions
    await svc.look()
    assert states(svc)["SWD PUMP"] == "not_a_thing"


async def test_a_refused_decision_leaves_nothing_behind(svc, lattice):
    await svc.look()
    n = name(svc, "SWD PUMP")
    with pytest.raises(LatticeRefused):
        await svc.decide_name(n.id, "lt-NOTHING", "Sam")
    assert name(svc, "SWD PUMP").state == "waiting" and not lattice.records


async def test_a_line_that_lattice_lacks_waits_and_is_added(svc, lattice):
    await svc.look()
    assert join(svc, "NCS", "W-101").state == "known"
    c = join(svc, "SCS", "W-104")
    assert (c.state, c.relation) == ("waiting", "lift_gas_from")
    await svc.decide_connection(c.id, True, "Sam")
    [added] = [r for r in lattice.relations if r["source"] == "dossier.documents"]
    assert (added["type"], added["from_entity"], added["to_entity"]) == ("lift_gas_from", "lt-W-104", "lt-SCS")
    assert (await svc.decide_connection(c.id, False, "Sam")).state == "refused"
    assert not [r for r in lattice.relations if r["source"] == "dossier.documents"]


async def test_what_can_not_be_accepted(svc):
    await svc.look()
    with pytest.raises(Conflict, match="already"):
        await svc.decide_connection(join(svc, "NCS", "W-101").id, True, "Sam")
    with pytest.raises(Conflict, match="which two things"):
        await svc.decide_connection(join(svc, "SWD", "SWD PUMP").id, True, "Sam")
    with pytest.raises(LookupError):
        await svc.decide_connection("con_none", True, "Sam")
    spec = svc.store.setups()["northfield"].stored() | {"connections": []}
    svc.set_up("northfield", Setup.model_validate(spec), "test")
    await svc.look()
    with pytest.raises(ValueError, match="say which relation"):
        await svc.decide_connection(join(svc, "SCS", "W-104").id, True, "Sam")


@pytest.mark.parametrize("by", ["agent:seer", "service:conn", " "])
async def test_only_a_person_decides(svc, by):
    await svc.look()
    with pytest.raises(PermissionError):
        await svc.decide_name(name(svc, "SWD PUMP").id, "lt-SWD-P", by)
    with pytest.raises(PermissionError):
        await svc.decide_connection(join(svc, "SCS", "W-104").id, True, by)


async def test_a_new_version_is_read_and_compared(svc, tmp_path):
    write(tmp_path, "# One\nShut W-101.\n# Two\nTell the pumper.\n")
    await svc.look()
    write(tmp_path, "# One\nShut W-102.\n# Two\nTell the pumper.\n")
    assert (await svc.look())["read"] == 1
    [doc] = svc.store.documents(q="note")
    changes = svc.changes(doc.id)
    assert [f.text for f in changes["added"]] == ["Shut W-102."] and [f.text for f in changes["gone"]] == ["Shut W-101."]
    assert [f.cite for f in svc.facts(document_id=doc.id)[0]][0] == "note, version 2, “One”, line 1"
    assert svc.facts(q="shut w-101")[1] == 0  # what a former version said no longer counts


async def test_a_version_that_says_far_less_is_held(svc, tmp_path):
    whole = "".join(f"# Step {n}\nDo {n}.\n" for n in range(6))
    write(tmp_path, whole)
    await svc.look()
    write(tmp_path, "# Step 1\nDo 1.\n")
    await svc.look()
    [doc] = svc.store.documents(q="note")
    held = svc.store.versions(doc.id)[0]
    assert held.state == "held" and svc.facts(document_id=doc.id)[1] == 6 and "let it through" in doc.problem
    with pytest.raises(PermissionError):
        await svc.decide_version(held.id, True, "agent:seer")
    after = await svc.decide_version(held.id, True, "Sam")
    assert after.current == held.id and after.problem is None and svc.facts(document_id=doc.id)[1] == 1
    with pytest.raises(Conflict):
        await svc.decide_version(held.id, True, "Sam")
    write(tmp_path, whole)
    await svc.look()
    write(tmp_path, "# Step 2\nDo 2.\n")
    await svc.look()
    after = await svc.decide_version(svc.store.versions(doc.id)[0].id, False, "Sam")
    assert after.problem is None and svc.facts(document_id=doc.id)[1] == 6


async def test_a_broken_file_keeps_what_the_last_one_said(svc, tmp_path):
    path = write(tmp_path, "# One\nShut W-101.\n")
    await svc.look()
    path.write_bytes(b"\xff\xfe")
    await svc.look()
    [doc] = svc.store.documents(q="note")
    assert "UTF-8" in doc.problem and svc.facts(document_id=doc.id)[1] == 1
    path.unlink()
    await svc.look()
    [doc] = svc.store.documents(q="note")
    assert doc.gone and svc.facts(document_id=doc.id)[1] == 1


async def test_old_versions_and_their_bytes_are_forgotten(svc, tmp_path):
    svc.cfg.keep = 2
    for n in range(4):
        write(tmp_path, f"# One\nStep {n}.\n")
        await svc.look()
    [doc] = svc.store.documents(q="note")
    assert [v.number for v in svc.store.versions(doc.id)] == [4, 3]
    assert len([p for p in (tmp_path / "files").rglob("*") if p.is_file()]) == 5  # two, and the sample's three


async def test_lattice_away_only_makes_names_wait(svc, lattice):
    lattice.away = True
    got = await svc.look()
    assert got["read"] == 3 and "doesn't answer" in got["away"]["lattice"] and states(svc)["W-101"] == "new"
    lattice.away = False
    assert (await svc.look())["away"] == {} and states(svc)["W-101"] == "matched"


async def test_a_source_away_takes_nothing_as_gone(svc, tmp_path):
    await svc.look()
    (tmp_path / "cmms.db").unlink()
    (tmp_path / "documents").rename(tmp_path / "elsewhere")
    got = await svc.look()
    assert set(got["away"]) == {"northfield/documents", "northfield/cmms"}
    assert not any(d.gone for d in svc.store.documents())


async def test_the_database_is_only_read(svc):
    rule = svc.store.setups()["northfield"].sources[1]
    with build_source(rule, svc.cfg)._open() as conn, pytest.raises(sqlite3.OperationalError, match="readonly"):
        conn.execute("DELETE FROM work_orders")


def test_a_table_with_too_many_rows_or_missing_is_not_read(svc):
    rule = svc.store.setups()["northfield"].sources[1].model_copy(deep=True)
    rule.tables[0].most = 1
    [item] = build_source(rule, svc.cfg).items()
    assert item.content is None and "more than 1 rows" in item.problem
    rule.tables[0].table = "nothing"
    [item] = build_source(rule, svc.cfg).items()
    assert item.content is None and "the table can't be read" in item.problem


async def test_a_large_file_or_a_way_out_of_the_folder_is_not_read(svc, tmp_path):
    (tmp_path / "secret.md").write_text("# Secret\nW-101\n")
    (tmp_path / "documents/procedures/link.md").symlink_to(tmp_path / "secret.md")
    svc.cfg.largest = 10
    await svc.look()
    assert not svc.store.documents(q="link") and svc.facts(q="secret")[1] == 0
    assert "this node reads up to 10" in svc.store.documents(type_="drawing")[0].problem


ONE_OPTION_TOO_MANY = {"match": "*", "type": "x", "reader": {"type": "text", "wrong": 1}}


@pytest.mark.parametrize(
    ("change", "why"),
    [
        ({"type": "ftp"}, "plug-in named 'ftp'"),
        ({"at": "nowhere"}, "isn't one of this node's: northfield"),
        ({"documents": []}, "which documents"),
        ({"documents": [ONE_OPTION_TOO_MANY]}, "takes no arguments"),
    ],
)
def test_a_setup_that_can_not_work_is_refused(svc, change, why):
    spec = svc.store.setups()["northfield"].stored()
    spec["sources"][0] |= change
    with pytest.raises(ValueError, match=why):
        svc.set_up("northfield", Setup.model_validate(spec), "test")


def test_an_exercise_shares_no_namespace_with_the_real_thing(svc):
    spec = svc.store.setups()["northfield"].stored() | {"exercise": False}
    with pytest.raises(ValueError, match="only one of them is an exercise"):
        svc.set_up("real", Setup.model_validate(spec), "test")


async def test_every_event_fits_its_kind(svc, tmp_path):
    path = write(tmp_path, "".join(f"# Step {n}\nDo {n}.\n" for n in range(6)))
    await svc.look()
    for let in (True, False):
        path.write_text("".join(f"# Step {n}\nDo {n}.\n" for n in range(1 if let else 0)))
        await svc.look()
        [doc] = svc.store.documents(q="note")
        await svc.decide_version(svc.store.versions(doc.id)[0].id, let, "Sam")
    path.write_bytes(b"\xff")
    await svc.look()
    path.unlink()
    await svc.look()
    path.write_text("# Back\nShut W-101.\n")
    await svc.look()
    await svc.decide_name(name(svc, "SWD PUMP").id, "lt-SWD-P", "Sam")
    for yes in (True, False):
        await svc.decide_connection(join(svc, "SCS", "W-104").id, yes, "Sam")
    svc.take_down("northfield", "Sam")
    await svc.outbox.flush()
    assert svc.outbox.unsent() == 0
    for env in svc.bus.published:
        validate(env.data, KINDS[str(env.kind)]["versions"][1])
        assert set(env.data) <= set(KINDS[str(env.kind)]["versions"][1]["properties"])
    assert {str(e.kind) for e in svc.bus.published} == set(KINDS)


async def test_the_loop_looks_when_it_starts(svc):
    import asyncio

    await svc.start()
    for _ in range(100):
        if svc.store.documents(type_="work order") and states(svc).get("W-101") == "matched":
            break
        await asyncio.sleep(0.05)
    await svc.stop()
    assert states(svc)["W-101"] == "matched"


def test_a_bad_interval_is_said():
    with pytest.raises(ValueError):
        Config.model_validate({"every": "soon"})
