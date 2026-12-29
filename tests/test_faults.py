"""What goes wrong at a site: a disk that is away, a file that no one may read, a person and a look at the same time."""

from __future__ import annotations

import asyncio
import shutil
import sqlite3

import pytest
from fastapi.testclient import TestClient

from dossier.app import create_app
from dossier.bus import MemoryBus, Outbox
from dossier.copies import _number
from dossier.db import Database
from dossier.lattice import LatticeRefused
from dossier.models import DocumentRule, Setup
from dossier.service import Conflict, _person
from dossier.sources import SourceAway, build_source


def write(folder, text: str, name: str = "note.md"):
    path = folder / "documents/procedures" / name
    path.write_text(text)
    return path


def note(svc, q: str = "note"):
    [doc] = svc.store.documents(q=q)
    return doc


def kinds(svc) -> list[str]:
    return [r["kind"].removeprefix("records.") for r in svc.db.query("SELECT kind FROM dossier_events ORDER BY seq")]


def change(svc, **sources):
    spec = svc.store.setups()["northfield"].stored()
    spec["sources"] = [s | sources.get(s["name"], {}) for s in spec["sources"] if sources.get(s["name"], {}) is not None]
    svc.set_up("northfield", Setup.model_validate(spec), "Sam")


# -- one bad file or site --------------------------------------------------------------------------------------------
async def test_a_file_that_goes_or_has_an_odd_name_does_not_stop_the_rest(svc, tmp_path, monkeypatch):
    odd = str(tmp_path / "documents/procedures").encode() + b"/a\xff.md"
    with open(odd, "wb") as f:
        f.write(b"# Odd\nW-101\n")
    write(tmp_path, "# One\nW-102\n")
    from pathlib import Path

    real = Path.read_bytes

    def refuse(self):
        if self.name == "note.md":
            raise PermissionError(13, "Permission denied")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", refuse)
    got = await svc.look()
    assert not got["away"] and "Permission denied" in note(svc).problem
    assert svc.facts(document_id=note(svc, "udcff").id)[1] == 1
    monkeypatch.setattr(Path, "read_bytes", real)
    await svc.look()
    assert note(svc).problem is None


async def test_one_site_that_fails_leaves_the_others(svc, monkeypatch):
    svc.set_up("harbor", svc.store.setups()["northfield"], "test")
    real = svc._item

    def fail(site, *a):
        if site == "northfield":
            raise RuntimeError("no")
        return real(site, *a)

    monkeypatch.setattr(svc, "_item", fail)
    got = await svc.look()
    assert got["read"] >= 3 and set(got["away"]) == {"northfield/documents", "northfield/cmms"}
    assert not svc.store.documents(["northfield"]) or svc.store.documents(["harbor"])


@pytest.mark.parametrize("match", ["/etc/*", "../x/*", "a/../../*", ""])
def test_a_rule_only_reaches_files_below_its_folder(match):
    with pytest.raises(ValueError, match="below"):
        DocumentRule(match=match, type="x", reader={"type": "text"})


async def test_too_large_is_forgotten_once_it_is_not(svc, tmp_path):
    path = write(tmp_path, "# One\nW-101\n")
    await svc.look()
    path.write_text("# One\nW-101\n" + "x" * 5000)
    svc.cfg.largest = 4000
    await svc.look()
    assert "bytes" in note(svc).problem
    path.write_text("# One\nW-101\n")
    await svc.look()
    assert note(svc).problem is None


# -- a disk that is away ---------------------------------------------------------------------------------------------
async def test_an_empty_folder_is_not_every_document_gone(svc, tmp_path):
    await svc.look()
    had = len([d for d in svc.store.documents() if d.source == "documents"])
    docs = tmp_path / "documents"
    docs.rename(tmp_path / "away")
    docs.mkdir()
    got = await svc.look()
    assert "a person has to say" in got["away"]["northfield/documents"]
    assert not any(d.gone for d in svc.store.documents())
    [m] = svc.missing.values()
    assert (len(m.documents), m.had) == (had, had)
    docs.rmdir()
    (tmp_path / "away").rename(docs)
    assert not (await svc.look())["away"] and not svc.missing
    assert "document.gone" not in kinds(svc)


async def test_a_person_says_that_they_are_gone_and_they_can_come_back(svc, api, tmp_path):
    shutil.copytree(tmp_path / "documents", tmp_path / "copy")
    for sub in ("drawings", "procedures"):
        shutil.rmtree(tmp_path / "documents" / sub)
    api.post("/api/look")
    [m] = api.get("/api/missing", params={"project": "field"}).json()["items"]
    assert api.get("/api/missing", params={"project": "other"}).json()["total"] == 0
    where = f"/api/missing/{m['site']}/{m['source']}/decide"
    assert api.post(where, json={"by": "agent:x"}).status_code == 403
    assert api.post(where, json={"by": "Sam"}).status_code == 200
    assert api.post(where, json={"by": "Sam"}).status_code == 404
    assert all(svc.store.document(d["id"]).gone for d in m["documents"])
    shutil.copytree(tmp_path / "copy", tmp_path / "documents", dirs_exist_ok=True)
    api.post("/api/look")
    assert not any(d.gone for d in svc.store.documents())
    assert kinds(svc).count("document.back") == len(m["documents"])


async def test_a_folder_that_no_one_may_look_into_keeps_what_was_in_it(svc, tmp_path, monkeypatch):
    import dossier.sources as sources

    write(tmp_path, "# One\nW-101\n")
    await svc.look()
    real = sources.os.scandir

    def refuse(path):
        if str(path).endswith("procedures"):
            raise PermissionError(13, "Permission denied")
        return real(path)

    monkeypatch.setattr(sources.os, "scandir", refuse)
    got = await svc.look()
    assert "procedures" in got["away"]["northfield/documents"] and not note(svc).gone


# -- a source or a site that is left out ------------------------------------------------------------------------------
async def test_lattice_keeps_no_copy_from_a_source_or_a_site_that_is_left_out(svc, lattice):
    tables = svc.store.setups()["northfield"].stored()["sources"][1]["tables"]
    tables[0]["copies"] = [{"thing": "equipment", "take": {"last_order": "number"}}]
    change(svc, cmms={"tables": tables})
    await svc.look()
    copied = {k for k, v in lattice.attributes.items() if v}
    assert copied
    svc.take_down("northfield", "Sam")
    assert all(d.gone for d in svc.store.documents())
    await svc.look()
    assert not any(lattice.attributes.values()) and not svc.store.told("northfield")
    assert not svc.limits()


async def test_a_source_that_is_left_out_is_gone(svc):
    await svc.look()
    change(svc, cmms=None)
    assert all(d.gone == (d.source == "cmms") for d in svc.store.documents())


async def test_a_site_moves_to_another_namespace_only_when_it_was_taken_down(svc):
    moved = Setup.model_validate(svc.store.setups()["northfield"].stored() | {"namespace": "elsewhere"})
    with pytest.raises(ValueError, match="take the site down first"):
        svc.set_up("northfield", moved, "Sam")
    svc.take_down("northfield", "Sam")
    assert svc.set_up("northfield", moved, "Sam").changed


# -- versions and what a person says ----------------------------------------------------------------------------------
async def test_an_older_version_never_replaces_a_newer_one(svc, tmp_path):
    long = "".join(f"# Step {n}\nDo {n}.\n" for n in range(6))
    path = write(tmp_path, long)
    await svc.look()
    path.write_text("# Step 1\nDo 1.\n")
    await svc.look()
    held = svc.store.versions(note(svc).id)[0]
    assert held.state == "held"
    path.write_text(long + "# More\nW-101\n")
    await svc.look()
    assert svc.store.version(held.id).state == "passed_over"
    with pytest.raises(Conflict, match="passed over"):
        await svc.decide_version(held.id, True, "Sam")


async def test_what_a_person_says_during_a_look_stays(svc):
    await svc.look()
    n = next(n for n in svc.store.names(states=["waiting"]) if n.text == "SWD PUMP")
    svc._asked.clear()
    real = svc.lattice.could_be

    async def slow(*a):
        if a[2] == n.text:
            await svc.decide_name(n.id, "lt-SWD-P", "Sam")
            return []
        return await real(*a)

    svc.lattice.could_be = slow
    await svc.look()
    got = svc.store.name(n.id)
    assert (got.state, got.entity, got.by) == ("matched", "lt-SWD-P", "Sam")


@pytest.mark.parametrize("by", ["agent:seer", " agent:seer", "Agent:seer", "SERVICE:dispatch", "agent : x", " "])
def test_only_a_person_decides(by):
    with pytest.raises(PermissionError):
        _person(by)


# -- Lattice ----------------------------------------------------------------------------------------------------------
async def test_one_record_that_lattice_refuses_leaves_the_others(svc, lattice):
    real, bad = lattice._answer, []

    def refuse(method, path, params, body):
        if method == "POST" and path == "records" and any(r["key"].endswith("#SWD") for r in body["records"]):
            bad.append(len(body["records"]))
            return None
        return real(method, path, params, body)

    lattice._answer = refuse
    told = await svc.lattice.tell("field", {k: {"source": "x", "key": f"a#{k}", "attributes": {}} for k in ("NCS", "SWD", "SCS")})
    assert set(told) == {"SWD"} and bad == [3, 1] and {"x:a#NCS", "x:a#SCS"} <= set(lattice.attributes)


async def test_a_name_that_lattice_refuses_is_said_and_the_rest_goes_on(svc, monkeypatch):
    real = svc.lattice.could_be

    async def refuse(ns, rules, text):
        if text == "SWD PUMP":
            raise LatticeRefused("no")
        return await real(ns, rules, text)

    monkeypatch.setattr(svc.lattice, "could_be", refuse)
    got = await svc.look()
    assert "SWD PUMP" in got["away"]["northfield/lattice"] and svc.store.connections(states=["waiting"])


# -- databases --------------------------------------------------------------------------------------------------------
def test_a_column_that_is_not_there_is_said(svc):
    rule = svc.store.setups()["northfield"].sources[1].model_copy(deep=True)
    rule.tables[0].columns = ["number", "equipmnt", 'x" FROM sqlite_master --']
    [item] = build_source(rule, svc.cfg).items()
    assert item.content is None and "no column equipmnt, x" in item.problem


def test_a_database_that_is_none_is_away(svc, tmp_path):
    (tmp_path / "cmms.db").write_bytes(b"not a database at all" * 100)
    with pytest.raises(SourceAway, match="can't be read"):
        list(build_source(svc.store.setups()["northfield"].sources[1], svc.cfg).items())


async def test_a_source_can_be_looked_at_less_often(svc, tmp_path):
    change(svc, cmms={"every": "1h"})
    await svc.look(due=True)
    db = sqlite3.connect(tmp_path / "cmms.db")
    db.execute("DELETE FROM work_orders WHERE number = (SELECT MIN(number) FROM work_orders)")
    db.commit()
    db.close()
    assert (await svc.look(due=True))["read"] == 0
    assert (await svc.look())["read"] == 1  # a person asked


# -- the store and the outbox -----------------------------------------------------------------------------------------
def test_nobody_waits_to_read_while_something_is_written(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    db = Database(f"sqlite:///{tmp_path}/x.db")
    db.script("CREATE TABLE t (n INTEGER)")
    with db.transaction(), ThreadPoolExecutor(1) as other:
        db.many("INSERT INTO t (n) VALUES (?)", [(1,), (2,)])
        assert db.one("SELECT COUNT(*) AS n FROM t") == {"n": 2}
        assert other.submit(db.one, "SELECT COUNT(*) AS n FROM t").result(5) == {"n": 0}
    assert db.one("SELECT COUNT(*) AS n FROM t") == {"n": 2}


async def test_the_outbox_outlives_a_store_that_fails_and_sends_its_own_ids():
    db, bus = Database(), MemoryBus()
    box = Outbox(db, bus, domain="records")
    real, fails = db.query, [True]

    def query(sql, params=()):
        if fails and "sent IS NULL ORDER" in sql:
            fails.clear()
            raise sqlite3.OperationalError("database is locked")
        return real(sql, params)

    db.query = query
    eid = box.record("site.set_up", "x", {"site": "x"})
    task = asyncio.create_task(box.run(0.01))
    for _ in range(200):
        await asyncio.sleep(0.01)
        if bus.published:
            break
    task.cancel()
    [env] = bus.published
    assert not fails and env.id == eid
    [row] = db.query("SELECT at FROM dossier_events")
    assert env.time.isoformat()[:19] == row["at"][:19]


async def test_names_that_only_old_versions_had_are_forgotten(svc, tmp_path):
    svc.cfg.keep = 1
    path = write(tmp_path, "# One\nW-101\n")
    await svc.look()
    path.write_text("# One\nW-102\n")
    await svc.look()
    rows = svc.db.query("SELECT text FROM dossier_names WHERE document_id = ?", (note(svc).id,))
    assert [r["text"] for r in rows] == ["W-102"]


def test_a_limit_is_a_number():
    assert _number(float("nan")) is None and _number("9" * 400) is None


# -- the API and the page ---------------------------------------------------------------------------------------------
def test_health_says_no_names_and_a_token_can_be_any_bytes(svc):
    svc.cfg.http.token = "t"
    svc.away = {"northfield/secret-source": "the folder /srv/private isn't there"}
    with TestClient(create_app(svc.cfg, svc, start=False)) as c:
        for path in ("/healthz", "/readyz"):
            assert "secret" not in c.get(path).text and "private" not in c.get(path).text
        assert c.get("/api/info", headers={"Authorization": "Bearer \xe9".encode("latin-1")}).status_code == 401
        assert "secret" in c.get("/api/info", headers={"Authorization": "Bearer t"}).text


def test_only_the_pages_own_scripts_run(api):
    r = api.get("/web")
    policy = r.headers["content-security-policy"]
    assert policy.count("'sha256-") == r.text.count("<script>") == 2 and "script-src 'unsafe" not in policy
    assert "<title>Dossier</title>" in r.text


def test_without_a_token_only_this_computer_is_served(monkeypatch, tmp_path):
    import uvicorn

    from dossier import cli

    seen = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: seen.update(kw))
    monkeypatch.setenv("DOSSIER_FILES", str(tmp_path))
    monkeypatch.setenv("DOSSIER_STORE", "memory")
    cli.main(["serve", "--host", "0.0.0.0"])
    assert seen["host"] == "127.0.0.1"
    monkeypatch.setenv("DOSSIER_TOKEN", "t")
    cli.main(["serve"])
    assert seen["host"] == "0.0.0.0"


# -- found when the fixes were reviewed ------------------------------------------------------------------------------
async def test_a_source_left_out_during_a_look_stays_gone(svc, monkeypatch):
    await svc.look()
    real, done = svc._source, []

    def slow(site, setup, rule):
        got = real(site, setup, rule)
        if rule.name == "documents" and not done:
            done.append(1)
            change(svc, cmms=None)
        return got

    monkeypatch.setattr(svc, "_source", slow)
    await svc.look()
    assert done and all(d.gone == (d.source == "cmms") for d in svc.store.documents())


async def test_a_site_that_moves_at_once_has_its_copies_moved(svc, monkeypatch):
    tables = svc.store.setups()["northfield"].stored()["sources"][1]["tables"]
    tables[0]["copies"] = [{"thing": "equipment", "take": {"last_order": "number"}}]
    change(svc, cmms={"tables": tables})
    await svc.look()
    calls, real = [], svc.lattice._call

    async def call(method, path, **kw):
        if "/records" in path:
            calls.append((method, path.split("/")[3]))
        return await real(method, path, **kw)

    monkeypatch.setattr(svc.lattice, "_call", call)
    had, setup = svc.store.told("northfield"), svc.store.setups()["northfield"].stored()
    svc.take_down("northfield", "Sam")
    svc.set_up("northfield", Setup.model_validate(setup | {"namespace": "elsewhere"}), "Sam")
    await svc.look()
    assert calls.count(("DELETE", "field")) == len(had) > 0 and calls[-1] == ("POST", "elsewhere")
    assert {ns for _, ns in svc.store.told("northfield").values()} == {"elsewhere"}


async def test_a_reader_that_ended_once_is_tried_again(svc, tmp_path, monkeypatch):
    from dossier.apart import Ended

    write(tmp_path, "# One\nW-101\n")
    real, fails = svc._read_apart.do, [2]

    def do(what, reader, content, *a):
        if content.startswith(b"# One") and fails[0]:
            fails[0] -= 1
            raise Ended("it ended")
        return real(what, reader, content, *a)

    monkeypatch.setattr(svc._read_apart, "do", do)
    for _ in range(2):  # it is said, and tried again
        await svc.look()
        assert "tried again" in note(svc).problem and not note(svc).current
    await svc.look()
    assert note(svc).problem is None and note(svc).current
    write(tmp_path, "# One\nW-102\n")
    fails[0] = 9
    for _ in range(5):
        await svc.look()
    assert fails[0] == 6 and svc.store.versions(note(svc).id)[0].state == "failed"


async def test_linked_folders_are_not_walked_round(svc, tmp_path):
    root = tmp_path / "documents"
    for a, b in (("one", "two"), ("two", "one")):
        (root / a).mkdir()
        (root / a / f"{a}.md").write_text("# X\nW-101\n")
        (root / a / "other").symlink_to(root / b)
    rule = svc.store.setups()["northfield"].sources[0].model_copy(deep=True)
    rule.documents = [DocumentRule(match="**/*.md", type="x", reader={"type": "text"})]
    keys = [i.key for i in build_source(rule, svc.cfg).items() if i.key.startswith(("one", "two"))]
    assert keys == ["one/one.md", "two/two.md"]
    rule.documents[0].match = "one/other/*.md"
    assert [i.key for i in build_source(rule, svc.cfg).items()] == ["one/other/two.md"]


async def test_a_new_setup_or_a_disk_that_was_away_is_not_made_to_wait(svc, tmp_path):
    change(svc, documents={"every": "1d"})
    (tmp_path / "documents").rename(tmp_path / "away")
    assert (await svc.look(due=True))["away"]
    (tmp_path / "away").rename(tmp_path / "documents")
    assert (await svc.look(due=True))["read"] >= 1
    setup = svc.store.setups()["northfield"]
    svc.take_down("northfield", "Sam")
    svc.set_up("northfield", setup, "Sam")
    await svc.look(due=True)
    assert not any(d.gone for d in svc.store.documents())


@pytest.mark.parametrize("match", ["./*.md", "docs//*.md", "docs/", "a/./b"])
def test_a_rule_with_an_empty_part_is_refused(match):
    with pytest.raises(ValueError, match="leave it out"):
        DocumentRule(match=match, type="x", reader={"type": "text"})


def test_where_a_fact_is_has_no_half_characters():
    from dossier.models import Spot
    from dossier.readers import Found, Read, clean

    read = Read([Found("feature", "x", Spot(feature="a\ud800"))])
    clean(read)
    assert read.facts[0].spot.feature == "a?"


async def test_a_site_taken_down_during_its_first_look(svc, monkeypatch):
    real, done = svc._item, []

    def slow(site, *a):
        if len(done) == 1:
            svc.take_down("northfield", "Sam")
        done.append(1)
        return real(site, *a)

    monkeypatch.setattr(svc, "_item", slow)
    await svc.look()
    assert all(d.gone for d in svc.store.documents())
    svc.db.execute("UPDATE dossier_documents SET gone = 0")  # as an older release left them
    assert not (await svc.look())["away"] and all(d.gone for d in svc.store.documents())


async def test_a_setup_that_this_release_does_not_take_stops_only_its_site(svc):
    good = svc.store.setups()["northfield"]
    svc.set_up("harbor", good, "Sam")
    await svc.look()
    svc.db.execute("UPDATE dossier_setups SET body = REPLACE(body, 'procedures/', './') WHERE site = 'northfield'")
    got = await svc.look()
    assert "leave it out" in got["away"]["northfield/setup"] and list(svc.store.setups()) == ["harbor"]
    assert not any(d.gone for d in svc.store.documents())
    moved = Setup.model_validate(good.stored() | {"namespace": "elsewhere"})
    with pytest.raises(ValueError, match="take the site down first"):
        svc.set_up("northfield", moved, "Sam")
    svc.take_down("harbor", "Sam")
    with pytest.raises(ValueError, match="only one of them is an exercise"):
        svc.set_up("harbor", Setup.model_validate(good.stored() | {"exercise": not good.exercise}), "Sam")
    svc.set_up("northfield", good, "Sam")
    assert not (await svc.look())["away"]
    svc.db.execute("UPDATE dossier_setups SET body = REPLACE(body, 'procedures/', './') WHERE site = 'northfield'")
    svc.take_down("northfield", "Sam")
    assert not (await svc.look())["away"]


async def test_a_rule_changed_while_its_source_is_read_is_looked_at_again(svc, monkeypatch):
    change(svc, cmms={"every": "1d"})
    real, done = svc._item, []

    def slow(site, setup, rule, item):
        if rule.name == "cmms" and not done:
            done.append(1)
            change(svc, cmms={"every": "2d"})
        return real(site, setup, rule, item)

    monkeypatch.setattr(svc, "_item", slow)
    await svc.look(due=True)
    assert done and ("northfield", "cmms") not in svc._looked
    await svc.look(due=True)
    assert ("northfield", "cmms") in svc._looked


def test_a_link_that_a_rule_names_is_followed(svc, tmp_path):
    root = tmp_path / "documents"
    (root / "v2/deep").mkdir(parents=True)
    (root / "v2/deep/a.md").write_text("# X\nW-101\n")
    (root / "cur").symlink_to(root / "v2")
    rule = svc.store.setups()["northfield"].sources[0].model_copy(deep=True)
    rule.documents = [DocumentRule(match="cur/**/*.md", type="x", reader={"type": "text"})]
    assert [i.key for i in build_source(rule, svc.cfg).items()] == ["cur/deep/a.md"]
