"""The HTTP API and the web page, served by ``dossier serve`` (default port 8106).

Every route except the page and ``/healthz`` needs ``Authorization: Bearer <DOSSIER_TOKEN>`` when a token is set.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response
from pydantic import BaseModel, Field

from . import __version__, cards
from .config import Config
from .db import Database
from .lattice import LatticeAway, LatticeRefused
from .models import Setup
from .node import guard, make_bus, mount_basics
from .service import Conflict, DossierService

Project = Annotated[str | None, Query(min_length=1, description="Only of this project, as GET /api/projects names it")]
States = Annotated[list[str] | None, Query(description="Only in this state; may be given more than once")]
Limit = Annotated[int, Query(ge=1, le=1000)]
Offset = Annotated[int, Query(ge=0)]

STATUS: dict[type[Exception], int] = {
    LookupError: 404,
    Conflict: 409,
    PermissionError: 403,
    ValueError: 422,
    LatticeRefused: 422,
    LatticeAway: 502,
}


class NameDecision(BaseModel):
    entity: str | None = Field(None, description="The thing's Lattice id; none says that the words name no thing")
    by: str = Field(description="The person who says so")
    why: str = ""


class ConnectionDecision(BaseModel):
    accept: bool
    by: str = Field(description="The person who says so")
    relation: str | None = Field(None, description="The relation type, when the site's setup has no rule for it")


class VersionDecision(BaseModel):
    let_through: bool
    by: str = Field(description="The person who says so")


class GoneDecision(BaseModel):
    by: str = Field(description="The person who says so")


def build_service(cfg: Config) -> DossierService:
    return DossierService(cfg, Database(cfg.store), make_bus(cfg))


def create_app(cfg: Config, service: DossierService | None = None, *, start: bool = True) -> FastAPI:
    svc = service or build_service(cfg)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if start:
            await svc.start()
        try:
            yield
        finally:
            if start:
                await svc.stop()

    app = FastAPI(
        title="Dossier",
        version=__version__,
        lifespan=lifespan,
        description="What other systems and documents say, as facts that say where they came from.",
    )
    app.state.service = svc
    g = guard(cfg.http.token)
    mount_basics(app, lambda: {"ok": True, "site": cfg.site, "away": len(svc.away)})

    async def say(request: Request, e: Exception) -> JSONResponse:
        status = next(code for kind, code in STATUS.items() if isinstance(e, kind))
        return JSONResponse({"detail": str(e.args[0] if e.args else e)}, status_code=status)

    for kind in STATUS:
        app.add_exception_handler(kind, say)

    @app.get("/", include_in_schema=False)
    async def page() -> RedirectResponse:
        return RedirectResponse("web")

    @app.get("/readyz", include_in_schema=False)
    async def ready() -> JSONResponse:
        """Which source it is, and why, is in ``/api/info``, which needs the token."""
        checks = {
            "relay": svc.bus.connected,
            "lattice": "lattice" not in svc.away,
            "sources": not (svc.away.keys() - {"lattice"}),
        }
        ok = all(checks.values())
        return JSONResponse({"detail": "ready" if ok else "not ready", "checks": checks}, status_code=200 if ok else 503)

    @app.get("/api/info", dependencies=g, summary="What this node is")
    def info() -> dict[str, Any]:
        return svc.info() | {"version": __version__}

    @app.get("/api/projects", dependencies=g, summary="The projects Dossier reads for")
    def projects() -> list[dict[str, Any]]:
        return svc.projects()

    # -- setups ------------------------------------------------------------------------------------------------------
    @app.get("/api/setups", dependencies=g, summary="What each site has Dossier read")
    def setups() -> list[dict[str, Any]]:
        return svc.store.setup_rows()

    @app.get("/api/setups/{site}", dependencies=g, summary="What one site has Dossier read")
    def setup(site: str) -> dict[str, Any]:
        found = next((s for s in svc.store.setup_rows() if s["site"] == site), None)
        if found is None:
            raise HTTPException(404, f"no setup for {site}")
        return found

    @app.put("/api/setups/{site}", dependencies=g, summary="Set a site up")
    async def set_up(site: str, body: Setup, by: str = "api", dry_run: bool = False) -> dict[str, Any]:
        """In place of what the site had. The same setup again changes nothing; ``dry_run`` only checks it."""
        return svc.set_up(site, body, by, dry_run=dry_run).model_dump(mode="json")

    @app.delete("/api/setups/{site}", dependencies=g, summary="Stop reading for a site")
    async def take_down(site: str, by: str = "api") -> dict[str, Any]:
        """What was read is kept."""
        return svc.take_down(site, by)

    @app.post("/api/look", dependencies=g, summary="Look at the sources now")
    async def look(site: str | None = None) -> dict[str, Any]:
        return await svc.look(site)

    @app.get("/api/missing", dependencies=g, summary="What sources no longer have, when it is most of it")
    async def missing(project: Project = None) -> dict[str, Any]:
        """More than half of a source's documents at once is more like a disk that isn't there, so they aren't taken as gone until
        a person says so. When they are back, they are no longer missing."""
        sites = svc.sites_of(project)
        rows = [m for m in svc.missing.values() if sites is None or m.site in sites]
        return {"items": [m.model_dump(mode="json") for m in rows], "total": len(rows)}

    @app.post("/api/missing/{site}/{source}/decide", dependencies=g, summary="Say that they are gone")
    async def let_go(site: str, source: str, body: GoneDecision) -> dict[str, Any]:
        return (await svc.let_go(site, source, body.by)).model_dump(mode="json")

    # -- documents ---------------------------------------------------------------------------------------------------
    @app.get("/api/documents", dependencies=g, summary="Every document and table")
    def documents(
        q: str | None = None, type: str | None = None, project: Project = None, limit: Limit = 100, offset: Offset = 0
    ) -> dict[str, Any]:
        rows = svc.store.documents(svc.sites_of(project), type, q)
        return {"items": [d.model_dump(mode="json") for d in rows[offset : offset + limit]], "total": len(rows)}

    @app.get("/api/documents/{document_id}", dependencies=g, summary="One document with its versions")
    def document(document_id: str) -> dict[str, Any]:
        doc = svc.store.document(document_id)
        return doc.model_dump(mode="json") | {"versions": [v.model_dump(mode="json") for v in svc.store.versions(doc.id)]}

    @app.get("/api/documents/{document_id}/changes", dependencies=g, summary="What the newest version says that the last didn't")
    def changes(document_id: str) -> dict[str, Any]:
        got = svc.changes(document_id)
        return got | {k: [f.model_dump(mode="json") for f in got[k]] for k in ("added", "gone")}

    @app.get("/api/versions/{version_id}/file", dependencies=g, summary="The version itself, as it came")
    def file(version_id: str) -> Response:
        v = svc.store.version(version_id)
        # Never shown as a page of this address: a document can have a script in it.
        headers = {"Content-Disposition": "attachment", "X-Content-Type-Options": "nosniff"}
        return Response(svc.store.content(v), media_type=v.media, headers=headers)

    @app.get("/api/versions/{version_id}/pages/{page}", dependencies=g, summary="One page, as a picture")
    def picture(version_id: str, page: int) -> Response:
        return Response(svc.picture(version_id, page), media_type="image/png", headers={"Cache-Control": "private, max-age=3600"})

    @app.post("/api/versions/{version_id}/decide", dependencies=g, summary="Let a held version through, or refuse it")
    async def decide_version(version_id: str, body: VersionDecision) -> dict[str, Any]:
        return (await svc.decide_version(version_id, body.let_through, body.by)).model_dump(mode="json")

    # -- facts -------------------------------------------------------------------------------------------------------
    @app.get("/api/facts", dependencies=g, summary="What documents say")
    def facts(
        q: str | None = None,
        entity: Annotated[str | None, Query(description="Only about this thing, by its Lattice id")] = None,
        document: str | None = None,
        version: Annotated[str | None, Query(description="What this version said; the current ones when left out")] = None,
        kind: str | None = None,
        type: Annotated[str | None, Query(description="Only in documents of this type")] = None,
        copied: Annotated[bool, Query(description="Only what Lattice gets a copy of")] = False,
        project: Project = None,
        site: str | None = None,
        limit: Limit = 100,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """Each with its place in the document, and the things it names."""
        rows, total = svc.facts(
            q=q,
            entity=entity,
            document_id=document,
            version_id=version,
            kind=kind,
            type_=type,
            copied=copied,
            project=project,
            site=site,
            limit=limit,
            offset=offset,
        )
        return {"items": [f.model_dump(mode="json") for f in rows], "total": total}

    @app.get("/api/facts/{fact_id}", dependencies=g, summary="One fact")
    def fact(fact_id: str) -> dict[str, Any]:
        return svc.fact(fact_id).model_dump(mode="json")

    @app.get("/api/limits", dependencies=g, summary="The limits that documents give")
    def limits(
        project: Project = None,
        entity: Annotated[str | None, Query(description="Only of this thing, by its Lattice id")] = None,
        limit: Limit = 100,
        offset: Offset = 0,
    ) -> dict[str, Any]:
        """What a reading of a thing should stay below or above, each with its place. None sets an alarm: Sigint shows them
        beside its own, and a person decides."""
        rows = svc.limits(project, entity)
        return {"items": [x.model_dump(mode="json") for x in rows[offset : offset + limit]], "total": len(rows)}

    @app.get("/api/cards", dependencies=g, summary="What to show about one thing")
    def things_cards(
        entity: Annotated[str, Query(min_length=1, description="The thing, by its Lattice id")],
        inside: Annotated[list[str], Query(max_length=1000, description="The ids of the things in it")] = [],  # noqa: B006
    ) -> dict[str, Any]:
        """What records and documents say about it, as the cards that every piece offers in one shape. ``inside`` is for the
        rows about what is in it that somebody has to do something about."""
        return {"cards": cards.about(svc, entity, inside)}

    # -- maps --------------------------------------------------------------------------------------------------------
    @app.get("/api/layers", dependencies=g, summary="The map files, each as a layer to draw")
    def layers(project: Project = None) -> dict[str, Any]:
        rows = svc.layers(project)
        return {"items": [x.model_dump(mode="json") for x in rows], "total": len(rows)}

    @app.get("/api/layers/{layer_id}", dependencies=g, summary="One layer, as GeoJSON")
    def layer(layer_id: str) -> dict[str, Any]:
        """A FeatureCollection in longitude and latitude (WGS 84). Each feature's ``properties`` are its file's, with ``fact_id``,
        ``cite``, ``names`` and, when it is a thing that Lattice has, ``entity``."""
        return svc.layer(layer_id)

    # -- what a person decides ---------------------------------------------------------------------------------------
    @app.get("/api/names", dependencies=g, summary="Names in documents, and which thing each is")
    def names(
        state: States = None, document: str | None = None, project: Project = None, limit: Limit = 100, offset: Offset = 0
    ) -> dict[str, Any]:
        """``state=waiting`` has those that need a person."""
        rows = svc.store.names(svc.sites_of(project), state or (), document)
        return {"items": [n.model_dump(mode="json") for n in rows[offset : offset + limit]], "total": len(rows)}

    @app.post("/api/names/{name_id}/decide", dependencies=g, summary="Say which thing a name is")
    async def decide_name(name_id: str, body: NameDecision) -> dict[str, Any]:
        return (await svc.decide_name(name_id, body.entity, body.by, body.why)).model_dump(mode="json")

    @app.get("/api/connections", dependencies=g, summary="What drawings join, and whether Lattice has it")
    def connections(
        state: States = None, document: str | None = None, project: Project = None, limit: Limit = 100, offset: Offset = 0
    ) -> dict[str, Any]:
        rows = svc.store.connections(svc.sites_of(project), state or (), document)
        return {"items": [c.model_dump(mode="json") for c in rows[offset : offset + limit]], "total": len(rows)}

    @app.post("/api/connections/{connection_id}/decide", dependencies=g, summary="Accept or refuse a connection")
    async def decide_connection(connection_id: str, body: ConnectionDecision) -> dict[str, Any]:
        """Accepted, it becomes a relation in Lattice."""
        return (await svc.decide_connection(connection_id, body.accept, body.by, body.relation)).model_dump(mode="json")

    return app
