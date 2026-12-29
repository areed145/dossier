"""What Dossier asks Lattice, and what it tells it: what a person said a name means, a connection they
accepted, the shape that a map has of a thing, and the key facts that the setup copies.

What Dossier tells Lattice is kept there under the record source it is from, such as ``dossier.cmms``, so that a site can say
whose word goes first. ``ref`` is such a record: its source, a colon and its key."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import httpx

from .config import LatticeLink
from .models import Candidate, NameRules
from .settings import KEPT


class LatticeAway(Exception):
    """Lattice didn't answer, so nothing is decided yet."""


class LatticeRefused(Exception):
    """Lattice said no, and why."""


class Lattice:
    def __init__(self, link: LatticeLink, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.link = link
        headers = {"Authorization": f"Bearer {link.token}"} if link.token else {}
        self.http = httpx.AsyncClient(
            base_url=link.url or "", headers=headers, timeout=link.timeout, limits=KEPT, transport=transport
        )

    async def close(self) -> None:
        await self.http.aclose()

    async def _call(self, method: str, path: str, **kw: Any) -> Any:
        if not self.link.url:
            raise LatticeAway("this node has no lattice.url")
        try:
            r = await self.http.request(method, path, **kw)
        except httpx.HTTPError as e:
            raise LatticeAway(f"Lattice doesn't answer: {e or type(e).__name__}") from e
        if r.status_code >= 500 or r.status_code in (401, 403, 429):  # a token to put right, not an answer about the name
            raise LatticeAway(f"Lattice answered {r.status_code}")
        if r.status_code >= 400:
            try:
                why = r.json().get("error")
            except (ValueError, AttributeError):
                why = r.text[:300]
            raise LatticeRefused(str(why))
        return r.json()

    async def called(self, ns: str, refs: list[str]) -> dict[str, list[str]]:
        """The things that each reference names: an identifier, or a record of Dossier's own."""
        out: dict[str, list[str]] = {}
        for i in range(0, len(refs), 500):
            got = (await self._call("POST", f"/api/ns/{ns}/lookup", json={"refs": refs[i : i + 500]}))["entities"]
            out |= {ref: hit if isinstance(hit, list) else [hit] if hit else [] for ref, hit in got.items()}
        return out

    async def could_be(self, ns: str, rules: NameRules, text: str) -> list[Candidate]:
        params: dict[str, Any] = {"text": text, "scheme": rules.scheme, "limit": 5}
        params |= {"prefix": rules.prefix} if rules.prefix else {}
        params |= {"class": rules.classes} if rules.classes else {}
        got = await self._call("GET", f"/api/ns/{ns}/match", params=params)
        return [Candidate(**{k: t.get(k) for k in Candidate.model_fields}) for t in got["things"]]

    async def entity(self, ns: str, eid: str) -> dict[str, Any]:
        return dict(await self._call("GET", f"/api/ns/{ns}/entities/{eid}"))

    async def between(self, ns: str, a: str, b: str) -> list[dict[str, Any]]:
        """The relations that Lattice has between two things, whichever way they point."""
        got = await self._call("GET", f"/api/ns/{ns}/relations", params={"entity": a, "limit": 10_000})
        return [r for r in got["relations"] if {r["from_entity"], r["to_entity"]} == {a, b}]

    async def means(self, ns: str, ref: str, eid: str, by: str, why: str) -> int:
        """Keep that a name in a document is this thing, as a record of Dossier's that a person joined to it. Gives the decision's
        id, which takes it back."""
        source, key = ref.split(":", 1)
        # Not resolved on its own: for a moment there would be a new thing with this name.
        await self._call(
            "POST", f"/api/ns/{ns}/records", params={"resolve": "false"}, json={"source": source, "records": [{"key": key}]}
        )
        try:
            body = {"a": ref, "b": eid, "same": True, "by": by, "why": why}
            return int((await self._call("POST", f"/api/ns/{ns}/decisions", json=body))["id"])
        except (LatticeAway, LatticeRefused):
            await self._forget(ns, ref)  # alone it would become a new thing
            raise

    async def means_no_more(self, ns: str, ref: str, decision: int) -> None:
        """Take it back: the record first, so that it never stands alone."""
        await self._forget(ns, ref)
        try:
            await self._call("DELETE", f"/api/ns/{ns}/decisions/{decision}")
        except LatticeRefused:  # somebody took it back in Lattice already
            return

    async def tell(self, ns: str, records: dict[str, dict[str, Any]]) -> dict[str, str]:
        """Send what is said of things, each in Dossier's own record of a name. No record stands alone: it has the identifier that
        Lattice knows the thing by, or a person joined it. Gives those that it refused, and why."""
        ids, refused = list(records), {}
        for i in range(0, len(ids), 500):
            some = ids[i : i + 500]
            try:
                await self._call("POST", f"/api/ns/{ns}/records", json={"records": [records[k] for k in some]})
            except LatticeRefused:  # all of them, for one: so each by itself
                for k in some:
                    try:
                        await self._call("POST", f"/api/ns/{ns}/records", json={"records": [records[k]]})
                    except LatticeRefused as e:
                        refused[k] = str(e)
        return refused

    async def tell_no_more(self, ns: str, ref: str, joined: bool) -> None:
        """Take it back. The record stays when a person joined it, for the name still means that thing."""
        if joined:
            source, key = ref.split(":", 1)
            await self._call("POST", f"/api/ns/{ns}/records", json={"records": [{"source": source, "key": key}]})
        else:
            await self._forget(ns, ref)

    async def _forget(self, ns: str, ref: str) -> None:
        source, key = ref.split(":", 1)
        try:
            await self._call("DELETE", f"/api/ns/{ns}/records/{source}/{quote(key, safe='')}")
        except LatticeRefused:  # it had none
            return

    async def relate(self, ns: str, relation: str, start: str, end: str, ref: str, about: dict[str, Any]) -> None:
        source, key = ref.split(":", 1)
        body = {
            "source": source,
            "relations": [{"type": relation, "from": start, "to": end, "key": key, "attributes": about}],
        }
        await self._call("POST", f"/api/ns/{ns}/relations", json=body)

    async def relate_no_more(self, ns: str, start: str, ref: str) -> None:
        got = await self._call("GET", f"/api/ns/{ns}/relations", params={"entity": start, "limit": 10_000})
        for r in got["relations"]:
            if f"{r['source']}:{r['key']}" == ref:
                await self._call("DELETE", f"/api/ns/{ns}/relations/{r['id']}")
