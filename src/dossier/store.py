"""What Dossier keeps: documents, their versions, facts and names, in its own tables, and each version's bytes in a folder."""

from __future__ import annotations

import hashlib
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from relay import new_id

from .db import Database, dumps, iso, loads, now
from .models import Connection, Document, Fact, Name, Setup, Spot, Version
from .readers import Read
from .sources import Item

NAMES_OF = """SELECT fn.fact_id, fn.role, n.* FROM dossier_fact_names fn JOIN dossier_names n ON n.id = fn.name_id
              WHERE fn.fact_id IN ({}) ORDER BY n.text"""


def _marks(ids: list[str]) -> str:
    return ", ".join("?" * len(ids))


def _like(word: str) -> str:
    return "%" + word.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


class Store:
    def __init__(self, db: Database, files: Path) -> None:
        self.db, self.files = db, files
        db.migrate()

    # -- setups ------------------------------------------------------------------------------------------------------
    def setups(self) -> dict[str, Setup]:
        """Without those that this release no longer takes, which ``unfit`` has."""
        return self._setups()[0]

    def unfit(self) -> dict[str, str]:
        """Setups that an older release took, and why this one doesn't."""
        return self._setups()[1]

    def _setups(self) -> tuple[dict[str, Setup], dict[str, str]]:
        fit, unfit = {}, {}
        for r in self.setup_rows():
            try:
                fit[r["site"]] = Setup.model_validate(r["setup"])
            except ValidationError as e:
                unfit[r["site"]] = "; ".join(x["msg"].removeprefix("Value error, ") for x in e.errors())
        return fit, unfit

    def setup_rows(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT site, body, at, by FROM dossier_setups ORDER BY seq")
        return [{"site": r["site"], "at": r["at"], "by": r["by"], "setup": loads(r["body"])} for r in rows]

    def put_setup(self, site: str, setup: Setup, by: str) -> None:
        body, at = dumps(setup.stored()), iso(now())
        if not self.db.execute("UPDATE dossier_setups SET body = ?, at = ?, by = ? WHERE site = ?", (body, at, by, site)):
            self.db.execute("INSERT INTO dossier_setups (site, body, at, by) VALUES (?, ?, ?, ?)", (site, body, at, by))

    def remove_setup(self, site: str) -> None:
        self.db.execute("DELETE FROM dossier_setups WHERE site = ?", (site,))

    # -- documents ---------------------------------------------------------------------------------------------------
    @staticmethod
    def _document(r: dict[str, Any]) -> Document:
        return Document(**(r | {"gone": bool(r["gone"])}))

    def document(self, document_id: str) -> Document:
        if row := self.db.one("SELECT * FROM dossier_documents WHERE id = ?", (document_id,)):
            return self._document(row)
        raise LookupError(f"no document {document_id}")

    def find(self, site: str, source: str, key: str) -> Document | None:
        row = self.db.one("SELECT * FROM dossier_documents WHERE site = ? AND source = ? AND key = ?", (site, source, key))
        return self._document(row) if row else None

    def documents(self, sites: list[str] | None = None, type_: str | None = None, q: str | None = None) -> list[Document]:
        where, args = ["1 = 1"], []
        if sites is not None:
            where.append(f"site IN ({_marks(sites)})" if sites else "1 = 0")
            args += sites
        if type_:
            where.append("type = ?")
            args.append(type_)
        for word in (q or "").split():
            where.append("(LOWER(title) LIKE ? ESCAPE '\\' OR LOWER(key) LIKE ? ESCAPE '\\')")
            args += [_like(word)] * 2
        rows = self.db.query(f"SELECT * FROM dossier_documents WHERE {' AND '.join(where)} ORDER BY site, type, title, key", args)
        return [self._document(r) for r in rows]

    def add_document(self, site: str, source: str, item: Item) -> Document:
        at = str(iso(now()))
        doc = Document(
            id=f"doc_{new_id()}",
            site=site,
            source=source,
            key=item.key,
            title=item.title,
            type=item.type,
            first_seen=at,
            updated=at,
        )
        self.db.execute(
            "INSERT INTO dossier_documents (id, site, source, key, title, type, first_seen, updated) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (doc.id, site, source, item.key, item.title, item.type, at, at),
        )
        return doc

    def change_document(self, document_id: str, **fields: Any) -> None:
        fields["updated"] = iso(now())
        sets = ", ".join(f"{k} = ?" for k in fields)
        values = [int(v) if isinstance(v, bool) else v for v in fields.values()]
        self.db.execute(f"UPDATE dossier_documents SET {sets} WHERE id = ?", (*values, document_id))

    # -- versions ----------------------------------------------------------------------------------------------------
    @staticmethod
    def _version(r: dict[str, Any]) -> Version:
        return Version(**{k: v for k, v in r.items() if k != "reading"} | {"problems": loads(r["problems"])})

    def version(self, version_id: str) -> Version:
        if row := self.db.one("SELECT * FROM dossier_versions WHERE id = ?", (version_id,)):
            return self._version(row)
        raise LookupError(f"no version {version_id}")

    def versions(self, document_id: str) -> list[Version]:
        rows = self.db.query("SELECT * FROM dossier_versions WHERE document_id = ? ORDER BY number DESC", (document_id,))
        return [self._version(r) for r in rows]

    def latest(self, document_id: str) -> tuple[str, str, str] | None:
        """The newest version's bytes, how it was read and its state, to tell whether there is anything new."""
        row = self.db.one(
            "SELECT sha256, reading, state FROM dossier_versions WHERE document_id = ? ORDER BY number DESC LIMIT 1",
            (document_id,),
        )
        return (row["sha256"], row["reading"], row["state"]) if row else None

    def add_version(self, doc: Document, content: bytes, media: str, reading: str, state: str, read: Read) -> Version:
        sha = hashlib.sha256(content).hexdigest()
        self._keep(sha, content)
        last = self.db.one("SELECT MAX(number) AS n FROM dossier_versions WHERE document_id = ?", (doc.id,))
        v = Version(
            id=f"ver_{new_id()}",
            document_id=doc.id,
            number=((last or {}).get("n") or 0) + 1,
            sha256=sha,
            media=media,
            state=state,
            pages=read.pages,
            facts=len(read.facts),
            problems=read.problems,
            at=str(iso(now())),
        )
        self.db.execute(
            "INSERT INTO dossier_versions (id, document_id, number, sha256, reading, media, state, pages, facts, problems, at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (v.id, doc.id, v.number, sha, reading, media, state, v.pages, v.facts, dumps(v.problems), v.at),
        )
        self._add_facts(doc, v, read)
        return v

    def _add_facts(self, doc: Document, v: Version, read: Read) -> None:
        ids = {r["text"]: r["id"] for r in self.db.query("SELECT id, text FROM dossier_names WHERE document_id = ?", (doc.id,))}
        facts, names = [], []
        joins: dict[tuple[str, str, str], None] = {}  # in order, and each once
        for seq, f in enumerate(read.facts):
            fid = f"fact_{new_id()}"
            spot = dumps(f.spot.model_dump(exclude_none=True))
            about = (f.kind, f.text, dumps(f.data), spot, f.confidence, dumps(f.copies), dumps(f.limits))
            facts.append((fid, v.id, doc.id, seq, *about))
            for said in f.names:
                if said.text not in ids:
                    ids[said.text] = f"name_{new_id()}"
                    names.append((ids[said.text], doc.id, doc.site, said.text, v.at))
                joins[fid, ids[said.text], said.role] = None
        self.db.many(
            "INSERT INTO dossier_facts (id, version_id, document_id, seq, kind, text, data, spot, confidence, copies, limits) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            facts,
        )
        self.db.many("INSERT INTO dossier_names (id, document_id, site, text, state, at) VALUES (?, ?, ?, ?, 'new', ?)", names)
        self.db.many("INSERT INTO dossier_fact_names (fact_id, name_id, role) VALUES (?, ?, ?)", list(joins))

    def set_version(self, version_id: str, state: str, by: str | None = None) -> None:
        self.db.execute("UPDATE dossier_versions SET state = ?, by = COALESCE(?, by) WHERE id = ?", (state, by, version_id))

    def make_current(self, doc: Document, version_id: str, by: str | None = None) -> None:
        self.db.execute(
            "UPDATE dossier_versions SET state = 'former' WHERE document_id = ? AND state = 'current' AND id <> ?",
            (doc.id, version_id),
        )
        self.set_version(version_id, "current", by)
        self.db.execute(  # what waited for a person is older than what is said now
            "UPDATE dossier_versions SET state = 'passed_over' WHERE document_id = ? AND state = 'held' AND number < "
            "(SELECT number FROM dossier_versions WHERE id = ?)",
            (doc.id, version_id),
        )
        self.change_document(doc.id, current=version_id, problem=None, gone=False)

    def prune(self, document_id: str, keep: int) -> list[str]:
        """Forget the oldest versions, with the names that only they had and nobody decided. Gives the bytes that nothing has now,
        for ``drop`` once that is written."""
        rows = self.db.query(
            "SELECT id, sha256, state FROM dossier_versions WHERE document_id = ? ORDER BY number DESC", (document_id,)
        )
        if not (old := [r for r in rows[keep:] if r["state"] != "current"]):
            return []
        self.db.many("DELETE FROM dossier_versions WHERE id = ?", [(r["id"],) for r in old])
        self.db.execute(
            """DELETE FROM dossier_names WHERE document_id = ? AND by IS NULL
               AND id NOT IN (SELECT name_id FROM dossier_fact_names) AND id NOT IN (SELECT name_id FROM dossier_told)
               AND id NOT IN (SELECT start_name FROM dossier_connections WHERE by IS NOT NULL)
               AND id NOT IN (SELECT end_name FROM dossier_connections WHERE by IS NOT NULL)""",
            (document_id,),
        )
        had = "SELECT 1 AS x FROM dossier_versions WHERE sha256 = ?"
        return [sha for sha in {r["sha256"] for r in old} if not self.db.one(had, (sha,))]

    def drop(self, shas: list[str]) -> None:
        for sha in shas:
            self._path(sha).unlink(missing_ok=True)

    def _path(self, sha: str) -> Path:
        return self.files / sha[:2] / sha

    def _keep(self, sha: str, content: bytes) -> None:
        path = self._path(sha)
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(content)
            part.replace(path)

    def content(self, v: Version) -> bytes:
        try:
            return self._path(v.sha256).read_bytes()
        except FileNotFoundError as e:
            raise LookupError(f"the bytes of {v.id} are no longer in {self.files}") from e

    # -- facts -------------------------------------------------------------------------------------------------------
    def facts(self, where: str, args: Iterable[Any], limit: int, offset: int = 0) -> tuple[list[Fact], int]:
        """Facts that fit, with ``f`` the fact, ``v`` its version and ``d`` its document."""
        tables = "dossier_facts f JOIN dossier_versions v ON v.id = f.version_id JOIN dossier_documents d ON d.id = f.document_id"
        args = list(args)
        count = self.db.one(f"SELECT COUNT(*) AS n FROM {tables} WHERE {where}", args)
        rows = self.db.query(
            f"SELECT f.*, v.number, d.title, d.site FROM {tables} WHERE {where} ORDER BY d.site, d.title, d.id, f.seq "
            f"LIMIT ? OFFSET ?",
            [*args, limit, offset],
        )
        names: dict[str, list[Name]] = {}
        for i in range(0, len(rows), 500):
            ids = [r["id"] for r in rows[i : i + 500]]
            for n in self.db.query(NAMES_OF.format(_marks(ids)), ids):
                fid, _ = n.pop("fact_id"), n.pop("role")
                names.setdefault(fid, []).append(self._name(n))
        out = []
        for r in rows:
            spot = Spot(**loads(r["spot"]))
            cite = ", ".join(x for x in (r["title"], f"version {r['number']}", spot.said()) if x)
            out.append(
                Fact(
                    id=r["id"],
                    document_id=r["document_id"],
                    version_id=r["version_id"],
                    site=r["site"],
                    kind=r["kind"],
                    text=r["text"],
                    data=loads(r["data"]),
                    spot=spot,
                    confidence=r["confidence"],
                    copies=loads(r["copies"]),
                    limits=loads(r["limits"]),
                    names=names.get(r["id"], []),
                    cite=cite,
                )
            )
        return out, int(count["n"]) if count else 0

    # -- names -------------------------------------------------------------------------------------------------------
    @staticmethod
    def _name(r: dict[str, Any]) -> Name:
        return Name(**{k: v for k, v in r.items() if k != "decision"} | {"could_be": loads(r["could_be"])})

    def name(self, name_id: str) -> Name:
        if row := self.db.one("SELECT * FROM dossier_names WHERE id = ?", (name_id,)):
            return self._name(row)
        raise LookupError(f"no name {name_id}")

    def decision(self, name_id: str) -> int | None:
        row = self.db.one("SELECT decision FROM dossier_names WHERE id = ?", (name_id,))
        return row["decision"] if row else None

    def names(
        self, sites: list[str] | None = None, states: Iterable[str] = (), document_id: str | None = None, limit: int = 1_000_000
    ) -> list[Name]:
        """The names in what documents say now, those of former versions left out."""
        where = [
            """EXISTS (SELECT 1 FROM dossier_fact_names fn JOIN dossier_facts f ON f.id = fn.fact_id
                    JOIN dossier_documents d ON d.current = f.version_id WHERE fn.name_id = n.id)"""
        ]
        args: list[Any] = []
        if sites is not None:
            where.append(f"n.site IN ({_marks(sites)})" if sites else "1 = 0")
            args += sites
        if states := list(states):
            where.append(f"n.state IN ({_marks(states)})")
            args += states
        if document_id:
            where.append("n.document_id = ?")
            args.append(document_id)
        rows = self.db.query(
            f"SELECT n.* FROM dossier_names n WHERE {' AND '.join(where)} ORDER BY n.document_id, n.text LIMIT ?", [*args, limit]
        )
        return [self._name(r) for r in rows]

    def set_name(self, name_id: str, state: str, *, was: Name | None = None, **fields: Any) -> bool:
        """Only if it is still as it ``was``, when that is given: a person may have decided it since. Says whether it did."""
        could = [c.model_dump() for c in fields.pop("could_be", [])]
        cols = {"state": state, "entity": None, "entity_name": None, "entity_kind": None, "decision": None, "by": None} | fields
        cols |= {"could_be": dumps(could), "at": iso(now())}
        sets = ", ".join(f"{k} = ?" for k in cols)
        still, args = "", []
        if was:
            still = " AND state = ? AND COALESCE(by, '') = ? AND COALESCE(entity, '') = ?"
            args = [was.state, was.by or "", was.entity or ""]
        return self.db.execute(f"UPDATE dossier_names SET {sets} WHERE id = ?{still}", (*cols.values(), name_id, *args)) > 0

    # -- what Lattice is told of things ------------------------------------------------------------------------------
    def of_things(self, site: str) -> dict[str, tuple[str, list[dict[str, Any]], dict[str, Any]]]:
        """For each name that a document says something of for Lattice, by the name's id: when that version was read, the shapes a
        map has of it, and the values that are copied."""
        rows = self.db.query(
            """SELECT fn.name_id, fn.role, n.text, v.at, f.kind, f.data, f.copies FROM dossier_fact_names fn
               JOIN dossier_names n ON n.id = fn.name_id JOIN dossier_facts f ON f.id = fn.fact_id
               JOIN dossier_versions v ON v.id = f.version_id JOIN dossier_documents d ON d.current = v.id
               WHERE (fn.role = 'thing' OR f.copies <> '{}') AND d.site = ? AND d.gone = 0 ORDER BY f.version_id, f.seq""",
            (site,),
        )
        out: dict[str, tuple[str, list[dict[str, Any]], dict[str, Any]]] = {}
        for r in rows:
            _, shapes, copies = out.setdefault(r["name_id"], (r["at"], [], {}))
            if r["role"] == "thing" and r["kind"] == "feature":
                shapes.append(loads(r["data"])["geometry"])
            copies.update(loads(r["copies"]).get(r["text"], {}))
        return out

    def told(self, site: str) -> dict[str, tuple[str, str | None]]:
        """What Lattice was last told of each name's thing, and in which namespace."""
        rows = self.db.query("SELECT t.* FROM dossier_told t JOIN dossier_names n ON n.id = t.name_id WHERE n.site = ?", (site,))
        return {r["name_id"]: (r["sent"], r["namespace"]) for r in rows}

    def told_sites(self) -> list[str]:
        rows = self.db.query(
            "SELECT DISTINCT n.site FROM dossier_told t JOIN dossier_names n ON n.id = t.name_id ORDER BY n.site"
        )
        return [r["site"] for r in rows]

    def set_told(self, name_id: str, sent: str | None, namespace: str | None = None) -> None:
        self.db.execute("DELETE FROM dossier_told WHERE name_id = ?", (name_id,))
        if sent:
            self.db.execute("INSERT INTO dossier_told (name_id, sent, namespace) VALUES (?, ?, ?)", (name_id, sent, namespace))

    # -- connections -------------------------------------------------------------------------------------------------
    def connect(self, document_id: str, site: str, version_id: str) -> None:
        """A row for each two things that a line of this version joins, unless there is one."""
        rows = self.db.query(
            """SELECT a.name_id AS a, b.name_id AS b FROM dossier_facts f
               JOIN dossier_fact_names a ON a.fact_id = f.id AND a.role = 'start'
               JOIN dossier_fact_names b ON b.fact_id = f.id AND b.role = 'end'
               WHERE f.version_id = ? AND f.kind = 'connection'""",
            (version_id,),
        )
        for r in rows:
            self.db.execute(
                "INSERT INTO dossier_connections (id, document_id, site, start_name, end_name, state, at) "
                "VALUES (?, ?, ?, ?, ?, 'new', ?) ON CONFLICT DO NOTHING",
                (f"con_{new_id()}", document_id, site, r["a"], r["b"], iso(now())),
            )

    def connections(
        self, sites: list[str] | None = None, states: Iterable[str] = (), document_id: str | None = None, only: str | None = None
    ) -> list[Connection]:
        """The connections in what drawings say now, each with its fact."""
        where, args = ["1 = 1"], []
        for col, value in (("c.document_id", document_id), ("c.id", only)):
            if value:
                where.append(f"{col} = ?")
                args.append(value)
        if sites is not None:
            where.append(f"c.site IN ({_marks(sites)})" if sites else "1 = 0")
            args += sites
        if states := list(states):
            where.append(f"c.state IN ({_marks(states)})")
            args += states
        rows = self.db.query(
            f"""SELECT c.*, MIN(f.id) AS fact_id FROM dossier_connections c
                JOIN dossier_fact_names a ON a.name_id = c.start_name AND a.role = 'start'
                JOIN dossier_fact_names b ON b.name_id = c.end_name AND b.role = 'end' AND b.fact_id = a.fact_id
                JOIN dossier_facts f ON f.id = a.fact_id JOIN dossier_documents d ON d.current = f.version_id
                WHERE {" AND ".join(where)}
                GROUP BY c.id, c.document_id, c.site, c.start_name, c.end_name, c.state, c.relation, c.by, c.at ORDER BY c.id""",
            args,
        )
        out = []
        for r in rows:
            start, end = self.name(r.pop("start_name")), self.name(r.pop("end_name"))
            out.append(Connection(**r, start=start, end=end))
        return out

    def set_connection(
        self, connection_id: str, state: str, relation: str | None = None, by: str | None = None, *, undecided: bool = False
    ) -> bool:
        """With ``undecided``, only if no person has decided it since. Says whether it did."""
        still = " AND by IS NULL" if undecided else ""
        done = self.db.execute(
            f"UPDATE dossier_connections SET state = ?, relation = ?, by = ?, at = ? WHERE id = ?{still}",
            (state, relation, by, iso(now()), connection_id),
        )
        return done > 0
