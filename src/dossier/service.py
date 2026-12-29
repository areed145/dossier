"""``DossierService``: look at every record source, keep what is new, read it into facts, and find out what they are about.
Shared by the API, the MCP server and the command line.

Dossier owns what a source says and where it says it. Lattice decides which thing a name is. Where Lattice can't be sure, a person
says, here, and Lattice is told.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
import re
import time
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any

from .apart import Apart, Ended, Stopped
from .bus import Bus, Outbox
from .config import Config
from .db import Database, dumps
from .lattice import Lattice, LatticeAway, LatticeRefused
from .maps import bounds, together
from .models import Connection, Document, Fact, Layer, Limit, Missing, Name, Plan, Setup, SourceRule, Version
from .readers import CannotRead, Read, build_reader
from .settings import parse_duration
from .sources import Item, SourceAway, build_source
from .store import Store, _like

log = logging.getLogger("dossier")

OPEN = ("waiting",)  # what needs a person
TRIES = 3  # looks at which a file may end the reader before it is taken as one that can't be read
ASK_AGAIN = 3600.0  # seconds before Lattice is asked again what a name could be that it has nothing by


class Again(Exception):
    """A document wasn't read this time, and is tried again at the next look."""


class Conflict(Exception):
    """It can't be done to the thing as it is now."""


def _person(by: str) -> str:
    """Only a person says what a name means or lets something through."""
    if not by.strip() or re.match(r"\s*(agent|service)\s*:", by, re.IGNORECASE):
        raise PermissionError("a person has to decide this: say who in `by`")
    return by.strip()


def _about(doc: Document) -> dict[str, Any]:
    return {"document_id": doc.id, "title": doc.title, "type": doc.type}


class DossierService:
    def __init__(self, cfg: Config, db: Database, bus: Bus, lattice: Lattice | None = None) -> None:
        self.cfg, self.db, self.bus = cfg, db, bus
        self.store = Store(db, Path(cfg.files))
        self.outbox = Outbox(db, bus, domain="records", keep=parse_duration(cfg.keep_events))
        self.lattice = lattice or Lattice(cfg.lattice)
        self.away: dict[str, str] = {}  # what couldn't be reached on the last look, and why
        self.missing: dict[tuple[str, str], Missing] = {}  # what a source no longer has, when that is most of it
        self._asked: dict[str, float] = {}
        self._looked: dict[tuple[str, str], float] = {}
        self._ended: Counter[tuple[str, str]] = Counter()  # how often reading a document's bytes ended the reader
        self._read_apart = Apart(cfg.memory_mb, cfg.seconds)
        self._show_apart = Apart(cfg.memory_mb, min(cfg.seconds, 60))
        self._looking = asyncio.Lock()
        self._deciding = asyncio.Lock()  # what a person says and what Lattice is told go one after the other
        self._wake = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []

    # -- running -----------------------------------------------------------------------------------------------------
    async def start(self) -> None:
        self._tasks.append(asyncio.create_task(self._connect(), name="dossier-connect"))
        self._tasks.append(asyncio.create_task(self._run(), name="dossier-look"))

    async def _connect(self) -> None:
        await self.bus.start()
        self.outbox.start()

    async def _run(self) -> None:
        every = parse_duration(self.cfg.every).total_seconds()
        while True:
            self._wake.clear()
            try:
                await self.look(due=True)
            except Exception:  # one bad look must not end the looking
                log.exception("looking at the sources failed; trying again in %s", self.cfg.every)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), every)

    async def stop(self) -> None:
        self._read_apart.stop()
        self._show_apart.stop()
        for t in self._tasks:
            t.cancel()
        for t in self._tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        await self.outbox.stop()
        await self.lattice.close()
        await self.bus.close()

    def info(self) -> dict[str, Any]:
        return {
            "name": "dossier",
            "site": self.cfg.site,
            "relay": self.cfg.relay.enabled,
            "connected": self.bus.connected,
            "sites": list(self.store.setups()),
            "folders": sorted(self.cfg.folders),
            "databases": sorted(self.cfg.databases),
            "unsent_events": self.outbox.unsent(),
            "away": dict(self.away),
        }

    # -- setups ------------------------------------------------------------------------------------------------------
    def set_up(self, site: str, setup: Setup, by: str, *, dry_run: bool = False) -> Plan:
        """What the site has Dossier read, in place of what it had. ``ValueError`` says what is wrong with it."""
        for s in setup.sources:
            try:
                build_source(s, self.cfg)
                for rule in s.documents:
                    build_reader(rule.reader)
            except (LookupError, TypeError) as e:  # a plug-in that isn't installed, or an option it doesn't take
                raise ValueError(f"source {s.name!r}: {e.args[0] if e.args else e}") from e
        old = self.store.setups()
        stored = ((r["site"], r["setup"]) for r in self.store.setup_rows())  # also those that this release doesn't take
        others = {s["namespace"]: name for name, s in stored if name != site and s.get("exercise", False) != setup.exercise}
        if other := others.get(setup.namespace):
            raise ValueError(f"{site} and {other} share the namespace {setup.namespace}, and only one of them is an exercise")
        had = old.get(site)
        where = had.namespace if had else self._stored(site).get("namespace")
        if where and where != setup.namespace:
            raise ValueError(
                f"{site} is in the namespace {where}, where Lattice has what its documents say: take the site down first"
            )
        changed = had is None or had.stored() != setup.stored()
        warnings = [] if self.cfg.lattice.url else ["this node has no lattice.url, so every name waits"]
        if changed and not dry_run:
            with self.db.transaction():
                self.store.put_setup(site, setup, by)
                self._sweep(site)
                self._event("site.set_up", site, site, {"holds": setup.holds()}, actor=by, namespace=setup.namespace)
        if not dry_run:
            if changed:
                self._look_anew(site)
            self._wake.set()
        return Plan(site=site, changed=changed, names=setup.holds(), warnings=warnings)

    def take_down(self, site: str, by: str) -> dict[str, Any]:
        """Stop reading for a site. What was read is kept, as documents that are gone, and Lattice's copies are taken back."""
        if not (stored := self._stored(site)):
            raise LookupError(f"no setup for {site}")
        with self.db.transaction():
            self._gone(self.store.documents([site]))
            self.store.remove_setup(site)
            self._event("site.taken_down", site, site, {}, actor=by, namespace=stored["namespace"])
        self._look_anew(site)
        self._wake.set()
        return {"site": site, "setup": stored}

    def _stored(self, site: str) -> dict[str, Any]:
        """The site's setup as it was sent, also one that this release no longer takes."""
        return next((r["setup"] for r in self.store.setup_rows() if r["site"] == site), {})

    def _look_anew(self, site: str) -> None:
        self.missing = {k: m for k, m in self.missing.items() if k[0] != site}
        self._looked = {k: at for k, at in self._looked.items() if k[0] != site}

    def _sweep(self, site: str | None = None) -> None:
        """What is from a source that no setup has is gone."""
        with self.db.transaction():
            unfit = self.store.unfit()
            asked = {(name, x.name) for name, s in self.store.setups().items() for x in s.sources}
            self._gone(
                d
                for d in self.store.documents([site] if site else None)
                if d.site not in unfit and (d.site, d.source) not in asked
            )

    def _setup(self, site: str) -> Setup:
        if site not in (all_ := self.store.setups()):
            raise LookupError(f"no setup for {site}")
        return all_[site]

    def sites_of(self, project: str | None) -> list[str] | None:
        """A project's sites, or None for every site."""
        if project is None:
            return None
        return [name for name, s in self.store.setups().items() if s.namespace == project]

    def projects(self) -> list[dict[str, Any]]:
        """The projects Dossier reads for, with how many names and connections there wait for a person."""
        setups = self.store.setups()
        waits = Counter(n.site for n in self.store.names(states=OPEN))
        waits.update(c.site for c in self.store.connections(states=OPEN))
        out = []
        for ns in dict.fromkeys(s.namespace for s in setups.values()):
            sites = [name for name, s in setups.items() if s.namespace == ns]
            out.append(
                {
                    "name": ns,
                    "sites": sites,
                    "exercise": setups[sites[0]].exercise,
                    "own": self.cfg.site in sites,
                    "open": sum(waits[s] for s in sites),
                    "urgent": 0,
                }
            )
        return sorted(out, key=lambda p: not p["own"])

    def _event(
        self,
        event: str,
        ref: str,
        site: str,
        data: dict[str, Any],
        *,
        actor: str | None = None,
        namespace: str | None = None,
        entities: list[str] | None = None,
    ) -> None:
        self.outbox.record(
            event,
            ref,
            {"site": site, "namespace": namespace or self._setup(site).namespace, **data},
            entities=entities,
            actor=actor,
        )

    # -- looking at the sources --------------------------------------------------------------------------------------
    async def look(self, site: str | None = None, *, due: bool = False) -> dict[str, Any]:
        """Look at every source of a site, or of every site, now: read what is new, then ask Lattice about the names. With
        ``due``, only at the sources whose own time has come."""
        async with self._looking:
            read = 0
            away: dict[str, str] = {}
            for name, setup in self.store.setups().items():
                if site not in (None, name):
                    continue
                for rule in setup.sources:
                    at, asked = f"{name}/{rule.name}", self.store.setups().get(name)
                    if asked is None or rule.name not in {x.name for x in asked.sources}:  # left out while this looked at others
                        continue
                    if due and not self._due(name, rule):
                        away |= {at: self.away[at]} if at in self.away else {}
                        continue
                    n, why = await asyncio.to_thread(self._source, name, setup, rule)
                    read += n
                    away |= {at: why} if why else {}
                if asked := self.store.setups().get(name):
                    away |= await self._settle(name, lambda name=name, asked=asked: self._match(name, asked))  # type: ignore[misc]
            await asyncio.to_thread(self._sweep)
            setups, unfit = self.store.setups(), self.store.unfit()
            away |= {f"{k}/setup": f"this release doesn't take the site's setup: {why}" for k, why in unfit.items()}
            for name in self.store.told_sites():
                if name not in setups and name not in unfit and site in (None, name):
                    away |= await self._settle(name, lambda name=name: self._tell(name, None))  # type: ignore[misc]
            self._read_apart.rest()
            self._show_apart.rest()
            kept = {} if site is None else {k: v for k, v in self.away.items() if k.split("/")[0] not in (site, "lattice")}
            self.away = kept | away
            return {"read": read, "away": away}

    def _due(self, site: str, rule: SourceRule) -> bool:
        last = self._looked.get((site, rule.name))
        return rule.every is None or last is None or time.monotonic() - last >= parse_duration(rule.every).total_seconds()

    @staticmethod
    async def _settle(site: str, ask: Callable[[], Awaitable[None]]) -> dict[str, str]:
        """Do one site's part with Lattice, and say what kept it from that. The other sites' goes on."""
        try:
            await ask()
        except LatticeAway as e:
            log.warning("names wait: %s", e)
            return {"lattice": str(e)}
        except LatticeRefused as e:
            log.warning("%s: %s", site, e)
            return {f"{site}/lattice": str(e)}
        except Exception as e:
            log.exception("%s: asking Lattice failed", site)
            return {f"{site}/lattice": f"asking Lattice failed ({type(e).__name__})"}
        return {}

    def _source(self, site: str, setup: Setup, rule: SourceRule) -> tuple[int, str | None]:
        """Read what is new in one source. Gives how many versions were read, and why it couldn't be looked at in full. A document
        it no longer has is marked so, and what it said is kept."""
        there, n, why = set(), 0, None
        self.missing.pop((site, rule.name), None)
        try:
            source = build_source(rule, self.cfg)
            for item in source.items():
                there.add(item.key)
                try:
                    n += self._item(site, setup, rule, item)
                except Stopped:
                    raise
                except Again as e:
                    why = str(e)
                except Exception as e:  # this document only
                    log.exception("%s/%s: %s failed", site, rule.name, item.key)
                    why = f"{item.title} couldn't be kept ({type(e).__name__})"
        except Stopped:
            return n, "Dossier is stopping"
        except (SourceAway, ValueError, LookupError) as e:  # ValueError: a folder that has left the node's file since
            log.warning("%s/%s: %s", site, rule.name, e)
            return n, str(e.args[0] if e.args else e)
        except Exception as e:  # a source is a plug-in
            log.exception("%s/%s: the source failed", site, rule.name)
            return n, f"the source failed ({type(e).__name__})"
        had = [d for d in self.store.documents([site]) if d.source == rule.name and not d.gone]
        lost = [d for d in had if d.key not in there]
        if (missed := [d for d in lost if source.asks_for(d.key)]) and len(missed) * 2 > len(had):  # more like an empty disk
            why = f"{len(missed)} of {len(had)} documents aren't there: a person has to say that they are gone"
            self.missing[site, rule.name] = Missing(site=site, source=rule.name, documents=missed, had=len(had))
            lost = [d for d in lost if d not in missed]
        with self.db.transaction():
            self._gone(lost)
        asked = self.store.setups().get(site)
        if why is None and asked and rule in asked.sources:  # else it is looked at again the next time, whatever its `every`
            self._looked[site, rule.name] = time.monotonic()
        return n, why

    def _gone(self, docs: Iterable[Document], by: str | None = None) -> None:
        for doc in docs:
            if not doc.gone:
                self.store.change_document(doc.id, gone=True)
                if ns := self._stored(doc.site).get("namespace"):  # else its site was taken down, which was told
                    self._event("document.gone", doc.id, doc.site, _about(doc), actor=by, namespace=ns)

    async def let_go(self, site: str, source: str, by: str) -> Missing:
        """A person says that the documents which a source no longer has are gone, and not just out of reach."""
        by = _person(by)
        if (missing := self.missing.get((site, source))) is None:
            raise LookupError(f"nothing of {site}/{source} is missing")
        with self.db.transaction():
            self._gone((self.store.document(d.id) for d in missing.documents), by)
        self.missing.pop((site, source), None)
        self.away.pop(f"{site}/{source}", None)
        self._wake.set()  # Lattice's copies are taken back on the next look
        return missing

    def _item(self, site: str, setup: Setup, rule: SourceRule, item: Item) -> int:
        doc = self.store.find(site, rule.name, item.key)
        if doc is None:
            with self.db.transaction():
                if site not in self.store.setups():  # taken down while this looked
                    return 0
                doc = self.store.add_document(site, rule.name, item)
        elif (had_gone := doc.gone) or (doc.title, doc.type) != (item.title, item.type):
            with self.db.transaction():
                self.store.change_document(doc.id, title=item.title, type=item.type, gone=False)
                doc = self.store.document(doc.id)
                if had_gone:
                    self._event("document.back", doc.id, site, _about(doc))
        if item.content is None:
            if doc.problem != item.problem:
                self.store.change_document(doc.id, problem=item.problem)
            return 0
        reader = build_reader(item.reader)
        how = [
            item.reader,
            reader.version,
            setup.names.patterns,
            *(c.model_dump(mode="json") for c in [*item.copies, *item.limits]),
        ]
        reading = hashlib.sha256(dumps(how).encode()).hexdigest()
        within = f"{reading} within {self.cfg.memory_mb} MB, {self.cfg.seconds} s"  # one that failed is tried again with more
        sha, *was = self.store.latest(doc.id) or ("", "", "")
        if sha == hashlib.sha256(item.content).hexdigest() and was[0] == (within if was[1] == "failed" else reading):
            if doc.problem and was[1] not in ("failed", "held"):  # it couldn't be read for a while, such as when it was too large
                self.store.change_document(doc.id, problem=None)
            return 0
        self._read(doc, item, setup.names.patterns, reading, within)
        return 1

    def _read(self, doc: Document, item: Item, patterns: list[str], reading: str, within: str) -> None:
        """Read one new version. It becomes the current one unless it can't be read, or says far less than the one before."""
        assert item.content is not None
        before = self.store.version(doc.current) if doc.current else None
        said = _about(doc)
        try:
            read = self._read_apart.do("read", item.reader, item.content, item.media, patterns, item.copies, item.limits)
            state, problem = "current", None
            self._ended.pop((doc.id, reading), None)
        except CannotRead as e:
            if isinstance(e, Ended) and self._ended[doc.id, reading] < TRIES - 1:  # it may not be the file's fault
                self._ended[doc.id, reading] += 1
                self.store.change_document(doc.id, problem=f"{e}. It is tried again")
                raise Again(f"{doc.title}: {e}") from e
            log.warning("%s: %s can't be read: %s", doc.site, doc.key, e)
            read, state, problem = Read([]), "failed", str(e)
        if state == "current" and before and len(read.facts) < before.facts / 2:
            state = "held"
            problem = f"it says {len(read.facts)} things, and the version before {before.facts}: a person has to let it through"
        with self.db.transaction():
            doc = self.store.document(doc.id)  # a person may have let a version through meanwhile
            if problem and not read.problems:
                read.problems = [problem]
            v = self.store.add_version(doc, item.content, item.media, within if state == "failed" else reading, state, read)
            said |= {"version_id": v.id, "number": v.number, "facts": v.facts, "problems": v.problems}
            if state == "current":
                self._accept(doc, v)
                self._event("document.read", doc.id, doc.site, said)
            else:
                self.store.change_document(doc.id, problem=problem)
                self._event(f"document.{state}", doc.id, doc.site, said | {"why": problem})
            unused = self.store.prune(doc.id, self.cfg.keep)
        self.store.drop(unused)

    def _accept(self, doc: Document, v: Version, by: str | None = None) -> None:
        self.store.make_current(doc, v.id, by)
        self.store.connect(doc.id, doc.site, v.id)

    async def decide_version(self, version_id: str, let_through: bool, by: str) -> Document:
        """Let a held version through, or refuse it and stay with the one before."""
        by = _person(by)
        with self.db.transaction():
            v = self.store.version(version_id)
            if v.state != "held":
                raise Conflict(f"version {v.number} isn't held: it is {v.state.replace('_', ' ')}")
            doc = self.store.document(v.document_id)
            if let_through:
                self._accept(doc, v, by)
            else:
                self.store.set_version(v.id, "refused", by)
                self.store.change_document(doc.id, problem=None)
            event = "document.let_through" if let_through else "document.refused"
            self._event(
                event,
                doc.id,
                doc.site,
                _about(doc) | {"version_id": v.id, "number": v.number, "by": by},
                actor=by,
            )
        if let_through:
            with contextlib.suppress(LatticeAway, LatticeRefused):
                await self._match(doc.site, self._setup(doc.site))
        return self.store.document(doc.id)

    # -- which thing a name is ---------------------------------------------------------------------------------------
    async def _match(self, site: str, setup: Setup) -> None:
        """Ask Lattice about each name that no person has decided, and compare each connection with what it has."""
        docs = {d.id: d for d in self.store.documents([site])}
        names = {self._ref(setup, docs[n.document_id], n): n for n in self.store.names([site]) if n.state != "not_a_thing"}
        waiting: dict[str, list[Name]] = {}
        refused: list[str] = []
        try:
            called = await self.lattice.called(setup.namespace, list(dict.fromkeys(ref for ref, _ in names)))
        except LatticeRefused as e:
            raise LatticeAway(f"Lattice refused to say which things the names are: {e}") from e
        for (ref, _), n in names.items():
            things = called[ref]
            if len(things) == 1:
                if n.entity != things[0]:  # new, or it was merged into another since
                    thing = await self.lattice.entity(setup.namespace, things[0])
                    kept = {"by": n.by, "decision": self.store.decision(n.id)} if n.by else {}
                    said = {"entity": things[0], "entity_name": thing["name"], "entity_kind": thing["kind"]}
                    self.store.set_name(n.id, "matched", was=n, **said, **kept)
                continue
            if n.state in ("waiting", "unknown") and time.monotonic() - self._asked.get(n.id, -ASK_AGAIN) < ASK_AGAIN:
                continue
            try:
                could = await self.lattice.could_be(setup.namespace, setup.names, n.text)
            except LatticeRefused as e:  # this one; the others can still be asked about
                refused.append(f"what {n.text} could be: {e}")
                continue
            self._asked[n.id] = time.monotonic()
            state = "waiting" if could and could[0].score >= setup.names.ask_from else "unknown"
            if (n.state, [c.id for c in n.could_be]) != (state, [c.id for c in could]):
                done = self.store.set_name(n.id, state, was=n, could_be=could)
                if done and state == "waiting" and n.state != "waiting":
                    waiting.setdefault(n.document_id, []).append(n)
        for document_id, of_it in waiting.items():
            told = {"document_id": document_id, "title": docs[document_id].title, "names": [n.text for n in of_it]}
            self._event("names.waiting", document_id, site, told)
        await self._compare(site, setup)
        await self._tell(site, setup)
        if refused:
            raise LatticeRefused(f"Lattice refused to say {refused[0]}{f', and {len(refused) - 1} more' if refused[1:] else ''}")

    def _ref(self, setup: Setup, doc: Document, n: Name) -> tuple[str, str]:
        """What Lattice knows a name by: its identifier, or once a person has said what it is, Dossier's own record of that."""
        return self._own(doc, n.text) if n.by else f"{setup.names.scheme}={setup.names.prefix}{n.text}", n.id

    def _own(self, doc: Document, said: str) -> str:
        """Dossier's own record in Lattice of something in a document, under the record source that the document is from."""
        return f"{self.cfg.lattice.source}.{doc.source}:{doc.site}/{doc.source}/{doc.key}#{said}"

    async def _compare(self, site: str, setup: Setup) -> None:
        for c in self.store.connections([site]):
            if c.by:
                continue
            state, relation = await self._standing(setup, c)
            if (state, relation) != (c.state, c.relation):
                if self.store.set_connection(c.id, state, relation, undecided=True) and state == "waiting":
                    self._event(
                        "connection.waiting",
                        c.id,
                        site,
                        self._told(c, relation),
                        entities=[str(c.start.entity), str(c.end.entity)],
                    )

    async def _tell(self, site: str, setup: Setup | None) -> None:
        async with self._deciding:
            await self._tell_now(site, setup)

    async def _tell_now(self, site: str, setup: Setup | None) -> None:
        """Tell Lattice what documents say of each thing whose name is matched, its shape and what the setup copies, and take back
        what none says now. With no ``setup``, the site was taken down, and all of it is."""
        names = {n.id: n for n in self.store.names([site])}
        docs = {d.id: d for d in self.store.documents([site])}
        sent, now_, records = self.store.told(site), {}, {}
        refused: dict[str, str] = {}
        for name_id, (_, ns) in list(sent.items()):  # the site was in another namespace before
            if setup and ns not in (None, setup.namespace):
                if why := await self._take_back(self.store.name(name_id), docs, str(ns), setup.namespace):
                    refused[name_id] = why
                del sent[name_id]
        for name_id, (at, shapes, copies) in self.store.of_things(site).items() if setup else ():
            assert setup
            n = names[name_id]
            if n.state != "matched" or name_id in refused:
                continue
            attributes = dict(copies)
            with contextlib.suppress(
                ValueError
            ):  # shapes that don't go together: the reader has said so, in the version's problems
                attributes |= {"geometry": together(shapes)} if shapes else {}
            if not attributes:
                continue
            now_[n.id] = hashlib.sha256(dumps([n.entity, n.by, attributes]).encode()).hexdigest()
            if sent.get(n.id, (None, None))[0] != now_[n.id]:
                source, key = self._own(docs[n.document_id], n.text).split(":", 1)
                record: dict[str, Any] = {"source": source, "key": key, "attributes": attributes, "observed_at": at}
                if not n.by:
                    record["identifiers"] = {setup.names.scheme: f"{setup.names.prefix}{n.text}"}
                records[n.id] = record
        if setup:
            refused |= await self.lattice.tell(setup.namespace, records)
            for name_id in records.keys() - refused.keys():
                self.store.set_told(name_id, now_[name_id], setup.namespace)
        for name_id in sent.keys() - now_.keys():
            ns = sent[name_id][1] or (setup.namespace if setup else None)
            if why := await self._take_back(self.store.name(name_id), docs, ns, ns):
                refused[name_id] = why
        if refused:
            first = next(iter(refused))
            more = f", and of {len(refused) - 1} more" if len(refused) > 1 else ""
            raise LatticeRefused(f"Lattice refused what is said of {self.store.name(first).text}: {refused[first]}{more}")

    async def _take_back(self, n: Name, docs: dict[str, Document], ns: str | None, now_in: str | None) -> str | None:
        """Take back what Lattice was told of a thing. Gives why, when Lattice refuses."""
        if ns:
            joined = n.state == "matched" and n.by is not None and ns == now_in
            try:
                await self.lattice.tell_no_more(ns, self._own(docs[n.document_id], n.text), joined=joined)
            except LatticeRefused as e:
                return str(e)
        self.store.set_told(n.id, None)
        return None

    async def _standing(self, setup: Setup, c: Connection) -> tuple[str, str | None]:
        """Whether Lattice has a connection, or what it would be there."""
        if not (c.start.entity and c.end.entity) or c.start.entity == c.end.entity:
            return "open_end", None
        try:
            had = await self.lattice.between(setup.namespace, c.start.entity, c.end.entity)
        except LatticeRefused as e:
            raise LatticeAway(f"Lattice refused to say what is connected: {e}") from e
        if had:
            return "known", had[0]["type"]
        rule = next((r for r in setup.connections if (r.start, r.end) == (c.start.entity_kind, c.end.entity_kind)), None)
        return "waiting", rule.relation if rule else None

    @staticmethod
    def _told(c: Connection, relation: str | None) -> dict[str, Any]:
        return {
            "connection_id": c.id,
            "document_id": c.document_id,
            "start": c.start.text,
            "end": c.end.text,
            "relation": relation,
        }

    async def decide_name(self, name_id: str, entity: str | None, by: str, why: str = "") -> Name:
        """A person says which thing a name in a document is, or with no ``entity``, that it is none. Lattice is told, so that any
        piece can look the name up there. It holds for the later versions of the document too."""
        by = _person(by)
        async with self._deciding:
            return await self._decide_name(name_id, entity, by, why)

    async def _decide_name(self, name_id: str, entity: str | None, by: str, why: str) -> Name:
        n = self.store.name(name_id)
        setup, doc = self._setup(n.site), self.store.document(n.document_id)
        own = self._own(doc, n.text)
        said: dict[str, Any] = {}
        if entity:
            e = await self.lattice.entity(setup.namespace, entity)
            said = {"entity": e["id"], "entity_name": e["name"], "entity_kind": e["kind"]}
        if (had := self.store.decision(n.id)) is not None:
            await self.lattice.means_no_more(setup.namespace, own, had)
            self.store.set_name(n.id, "new")  # should the next step fail, nothing says what Lattice no longer has
        if entity:
            reason = why or f"“{n.text}” in {doc.title}"
            self.store.set_told(n.id, None)  # its record is written anew, with nothing in it
            said["decision"] = await self.lattice.means(setup.namespace, own, said["entity"], by, reason)
        with self.db.transaction():
            self.store.set_name(n.id, "matched" if entity else "not_a_thing", by=by, **said)
            told = {
                "name_id": n.id,
                "document_id": doc.id,
                "title": doc.title,
                "text": n.text,
                "entity": said.get("entity"),
                "by": by,
            }
            self._event("name.decided", n.id, n.site, told, actor=by, entities=[said["entity"]] if entity else [])
        with contextlib.suppress(LatticeAway, LatticeRefused):
            await self._compare(n.site, setup)
            await self._tell_now(n.site, setup)
        return self.store.name(n.id)

    async def decide_connection(self, connection_id: str, accept: bool, by: str, relation: str | None = None) -> Connection:
        """A person says whether a line on a drawing is so. Accepted, it becomes a relation in Lattice."""
        by = _person(by)
        async with self._deciding:
            return await self._decide_connection(connection_id, accept, by, relation)

    async def _decide_connection(self, connection_id: str, accept: bool, by: str, relation: str | None) -> Connection:
        c = self._connection(connection_id)
        setup, doc = self._setup(c.site), self.store.document(c.document_id)
        own = self._own(doc, f"{c.start.text}>{c.end.text}")
        if c.state in ("open_end", "new", "known"):
            raise Conflict("Lattice has it already" if c.state == "known" else "it isn't known yet which two things it joins")
        relation = relation or c.relation
        start, end = str(c.start.entity), str(c.end.entity)
        if accept:
            if not relation:
                kinds = f"{c.start.entity_kind} to {c.end.entity_kind}"
                raise ValueError(f"say which relation it is: no rule of {c.site}'s setup fits {kinds}")
            rule = next((r for r in setup.connections if r.relation == relation), None)
            a, b = (end, start) if rule and rule.backward else (start, end)
            await self.lattice.relate(
                setup.namespace, relation, a, b, own, {"document": doc.title, "document_id": doc.id, "by": by}
            )
        elif c.state == "accepted":
            await self.lattice.relate_no_more(setup.namespace, start, own)
        with self.db.transaction():
            self.store.set_connection(c.id, "accepted" if accept else "refused", relation, by)
            event = "connection.accepted" if accept else "connection.refused"
            self._event(event, c.id, c.site, self._told(c, relation) | {"by": by}, actor=by, entities=[start, end])
        return self._connection(c.id)

    def _connection(self, connection_id: str) -> Connection:
        if not (found := self.store.connections(only=connection_id)):
            raise LookupError(f"no connection {connection_id} in what the drawings say now")
        return found[0]

    # -- reading what is kept ----------------------------------------------------------------------------------------
    def facts(
        self,
        *,
        q: str | None = None,
        entity: str | None = None,
        document_id: str | None = None,
        version_id: str | None = None,
        kind: str | None = None,
        type_: str | None = None,
        copied: bool = False,
        project: str | None = None,
        site: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[Fact], int]:
        """What documents say now, or one version said. Every word of ``q`` has to be in the text, its heading or
        the document's title."""
        where, args = [], []
        if version_id:
            where, args = ["f.version_id = ?"], [version_id]
        else:
            where = ["d.current = f.version_id"]
        for word in (q or "").split():
            where.append("(" + " OR ".join(f"LOWER({c}) LIKE ? ESCAPE '\\'" for c in ("f.text", "f.spot", "d.title")) + ")")
            args += [_like(word)] * 3
        if entity:
            of = "SELECT fn.fact_id FROM dossier_fact_names fn JOIN dossier_names n ON n.id = fn.name_id WHERE n.entity = ?"
            where.append(f"f.id IN ({of})")
            args.append(entity)
        if copied:
            where.append("f.copies <> '{}'")
        for col, value in (("f.document_id", document_id), ("f.kind", kind), ("d.type", type_), ("d.site", site)):
            if value:
                where.append(f"{col} = ?")
                args.append(value)
        if (sites := self.sites_of(project)) is not None:
            where.append(f"d.site IN ({', '.join('?' * len(sites))})" if sites else "1 = 0")
            args += sites
        return self.store.facts(" AND ".join(where), args, limit, offset)

    def limits(self, project: str | None = None, entity: str | None = None) -> list[Limit]:
        """The limits that documents give now, of the things that are known. One whose name still waits isn't among them, and
        neither is one in a document that its source no longer has."""
        spaces = {site: setup.namespace for site, setup in self.store.setups().items()}
        sites, out = self.sites_of(project), []
        where = "f.limits <> '[]' AND d.current = f.version_id AND d.gone = 0"
        for f in self.store.facts(where, [], 1_000_000)[0]:
            if f.site not in spaces or (sites is not None and f.site not in sites):
                continue
            at = self.store.version(f.version_id).at
            for x in f.limits:
                n = next(n for n in f.names if n.text == x["thing"])
                if not n.entity or entity not in (None, n.entity):
                    continue
                told = "\n".join((f.document_id, x["thing"], x["reading"], x["way"], x["called"]))
                out.append(
                    Limit(
                        id=f"lim_{hashlib.sha256(told.encode()).hexdigest()[:16]}",
                        namespace=spaces[f.site],
                        entity=n.entity,
                        entity_name=n.entity_name,
                        fact_id=f.id,
                        at=at,
                        **f.model_dump(include={"site", "document_id", "cite"}),
                        **{k: v for k, v in x.items() if k != "thing"},
                    )
                )
        return out

    # -- maps --------------------------------------------------------------------------------------------------------
    def layers(self, project: str | None = None) -> list[Layer]:
        """The map files as they are now, each as a layer to draw."""
        out = []
        for doc in self.store.documents(self.sites_of(project)):
            if doc.current and (found := self._features(doc.current)):
                v = self.store.version(doc.current)
                box = bounds([f.data["geometry"] for f in found])
                about = doc.model_dump(include={"id", "site", "type", "source", "gone"})
                out.append(Layer(**about, name=doc.title, version=v.number, features=len(found), bounds=box))
        return out

    def layer(self, document_id: str) -> dict[str, Any]:
        """One layer as a GeoJSON FeatureCollection. A feature's properties are those of its file, with the fact it is, where to
        look it up, the thing it is once that is known, and the things it names."""
        doc = self.store.document(document_id)
        if not doc.current or not (found := self._features(doc.current)):
            raise LookupError(f"{doc.title} is no map, or has nothing on it that can be read")
        features = []
        for f in found:
            own = next((n.entity for n in f.names if n.text == f.data["thing"]), None)
            about = {"fact_id": f.id, "cite": f.cite, "names": [{"text": n.text, "entity": n.entity} for n in f.names]}
            about |= {"entity": own} if own else {}
            features.append({"type": "Feature", "properties": f.data["properties"] | about, "geometry": f.data["geometry"]})
        return {"type": "FeatureCollection", "features": features}

    def _features(self, version_id: str) -> list[Fact]:
        return self.facts(version_id=version_id, kind="feature", limit=1_000_000)[0]

    def fact(self, fact_id: str) -> Fact:
        found, _ = self.store.facts("f.id = ?", [fact_id], 1)
        if not found:
            raise LookupError(f"no fact {fact_id}")
        return found[0]

    def changes(self, document_id: str) -> dict[str, Any]:
        """What the current version says that the one before didn't, and the other way round."""
        doc = self.store.document(document_id)
        now_ = self.store.version(doc.current) if doc.current else None
        former = next((v for v in self.store.versions(doc.id) if v.state == "former" and now_ and v.number < now_.number), None)
        if not now_ or not former:
            return {"from": None, "to": now_.number if now_ else None, "added": [], "gone": []}
        new, old = ({(f.kind, f.text): f for f in self.facts(version_id=v.id, limit=1_000_000)[0]} for v in (now_, former))
        return {
            "from": former.number,
            "to": now_.number,
            "added": [f for k, f in new.items() if k not in old],
            "gone": [f for k, f in old.items() if k not in new],
        }

    def picture(self, version_id: str, page: int) -> bytes:
        """One page of a PDF or a picture as a PNG, to see a fact where it is."""
        v = self.store.version(version_id)
        if not (v.media == "application/pdf" or v.media.startswith("image/")) or not 1 <= page <= v.pages:
            raise LookupError(f"version {v.number} has no page {page} to show")
        try:
            shown: bytes = self._show_apart.do("picture", self.store.content(v), v.media, page)
        except (CannotRead, Stopped) as e:
            raise LookupError(f"page {page} can't be shown: {e}") from e
        return shown
