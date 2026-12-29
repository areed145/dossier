"""``dossier demo``: run alone, on a made-up oilfield's drawing, procedure and work orders, with a stand-in for Lattice.

:class:`FakeLattice` knows a handful of things and keeps what it is told, in memory. The tests use it too.
"""

from __future__ import annotations

import json
import sqlite3
import tempfile
from importlib.resources import as_file, files
from pathlib import Path
from typing import Any
from urllib.parse import unquote

import httpx
import yaml

from .config import Config, LatticeLink
from .db import Database
from .lattice import Lattice
from .models import Setup
from .node import make_bus
from .service import DossierService

THINGS = {  # name: its kind, its description, and the words that could mean it
    "SWD-P": ("pump", "Disposal pump", ("SWD PUMP", "DISPOSAL PUMP")),
    "SWD": ("tank", "Water tank ahead of the disposal pump", ("SWD PUMP", "DISPOSAL PUMP")),
    "NCS": ("station", "Compressor station for north pads", ()),
    "SCS": ("station", "Compressor station for south pads", ()),
    "NCS-B": ("compressor", "Lift gas compressor B", ()),
    "TWR-S": ("tower", "Radio tower for south pads", ()),
} | {f"W-{n}": ("well", "Gas lift well", ()) for n in (101, 102, 103, 104, 106)}


class FakeLattice:
    """The few routes of Lattice's that Dossier calls, for things called ``northfield/<name>``."""

    def __init__(self) -> None:
        self.records: dict[str, str | None] = {}
        self.attributes: dict[str, dict[str, Any]] = {}  # what each record says of its thing
        self.decisions: dict[int, tuple[str, str]] = {}
        self.relations: list[dict[str, Any]] = []
        for well in ("W-101", "W-102", "W-103", "W-104"):
            self.relate("lift_gas_from", well, "NCS")
            self.relate("water_to", well, "SWD")
        self.relate("emptied_by", "SWD", "SWD-P")
        self.away = False

    def relate(self, kind: str, a: str, b: str, source: str = "register", key: str = "") -> None:
        self.relations.append(
            {
                "id": len(self.relations) + 1,
                "type": kind,
                "source": source,
                "key": key or f"{a}>{b}",
                "from_entity": f"lt-{a}",
                "to_entity": f"lt-{b}",
            }
        )

    def __call__(self, r: httpx.Request) -> httpx.Response:
        if self.away:
            raise httpx.ConnectError("refused")
        path = r.url.path.split("/", 4)[4]
        body = json.loads(r.content) if r.content else {}
        got = self._answer(r.method, path, dict(r.url.params), body)
        return httpx.Response(404 if got is None else 200, json=got or {"error": f"nothing at {path}"})

    def _answer(self, method: str, path: str, params: dict[str, str], body: dict[str, Any]) -> dict[str, Any] | None:
        what, _, rest = path.partition("/")
        if what == "lookup":
            return {"entities": {ref: self._named(ref) for ref in body["refs"]}}
        if what == "match":
            could = [n for n, (_, _, words) in THINGS.items() if params["text"] in words]
            return {
                "things": [self._thing(n) | {"score": 0.9 - 0.05 * i, "why": "it is described so"} for i, n in enumerate(could)]
            }
        if what == "entities":
            return self._thing(rest.removeprefix("lt-")) if rest.removeprefix("lt-") in THINGS else None
        if what == "relations" and method == "GET":
            return {"relations": [x for x in self.relations if params["entity"] in (x["from_entity"], x["to_entity"])]}
        if what == "relations" and method == "DELETE":
            self.relations = [x for x in self.relations if x["id"] != int(rest)]
        elif what == "relations":
            for x in body["relations"]:
                self.relate(x["type"], x["from"].removeprefix("lt-"), x["to"].removeprefix("lt-"), body["source"], x["key"])
        elif what == "records" and method == "DELETE":
            self.records.pop(ref := unquote(rest).replace("/", ":", 1), None)
            self.attributes.pop(ref, None)
        elif what == "records":
            for x in body["records"]:
                ref = f"{x.get('source') or body['source']}:{x['key']}"
                named = [self._named(f"{k}={v}") for k, v in x.get("identifiers", {}).items()]
                self.records[ref] = named[0] if named else self.records.get(ref)
                self.attributes[ref] = x.get("attributes", {})
        elif what == "decisions" and method == "DELETE":
            self.decisions.pop(int(rest))
        elif what == "decisions":
            self.records[body["a"]] = body["b"]
            self.decisions[n := len(self.decisions) + 1] = (body["a"], body["b"])
            return {"id": n}
        return {"ok": True}

    def _named(self, ref: str) -> str | None:
        name = ref.removeprefix("element=northfield/")
        return f"lt-{name}" if name in THINGS else self.records.get(ref)

    @staticmethod
    def _thing(name: str) -> dict[str, Any]:
        kind, description, _ = THINGS[name]
        return {"id": f"lt-{name}", "kind": kind, "name": f"northfield/{name}", "description": description}


def sample_setup() -> Setup:
    spec = yaml.safe_load(files("dossier").joinpath("sample/setup.yaml").read_text())
    return Setup.model_validate(spec | {"namespace": "field", "exercise": True})


def sample_service(folder: Path, store: str = "memory", lattice: FakeLattice | None = None, **options: Any) -> DossierService:
    """A service with the sample's files copied into ``folder``, and its site not set up yet. ``options`` are the node's."""
    with as_file(files("dossier").joinpath("sample")) as sample:
        for f in sample.rglob("*"):
            if f.is_file():
                to = folder / "documents" / f.relative_to(sample)
                to.parent.mkdir(parents=True, exist_ok=True)
                to.write_bytes(f.read_bytes())
    db = sqlite3.connect(folder / "cmms.db")
    db.executescript((folder / "documents" / "cmms.sql").read_text())
    db.close()
    cfg = Config(
        site="northfield",
        store=store,
        files=str(folder / "files"),
        folders={"northfield": str(folder / "documents")},
        databases={"northfield-cmms": f"sqlite:///{folder}/cmms.db"},
        lattice=LatticeLink(url="http://lattice.demo"),
        **options,
    )
    return DossierService(
        cfg, Database(store), make_bus(cfg), Lattice(cfg.lattice, httpx.MockTransport(lattice or FakeLattice()))
    )


def run(port: int) -> None:
    import uvicorn

    from .app import create_app

    with tempfile.TemporaryDirectory(prefix="dossier-demo-") as folder:
        svc = sample_service(Path(folder))
        svc.set_up("northfield", sample_setup(), "demo")
        print(f"Dossier's demo is at http://127.0.0.1:{port}, with a made-up oilfield. Everything goes when it stops.")
        uvicorn.run(create_app(svc.cfg, svc), host="127.0.0.1", port=port, log_level="warning")
