"""The ``map`` reader: a GeoJSON file or a zipped shapefile, as its features. Each is one fact, with its shape in longitude and
latitude (WGS 84), whatever coordinate system the file is in.

A file that doesn't say its system isn't guessed at: it isn't read until the site's setup names one.
"""

from __future__ import annotations

import io
import json
import math
import struct
import warnings
import zipfile
from collections.abc import Callable, Iterator
from pathlib import PurePosixPath
from typing import Any

import pyproj
import shapefile

from .models import Spot
from .readers import CannotRead, Found, Names, Read, Said, columns_said

DEPTH = {"Point": 0, "MultiPoint": 1, "LineString": 1, "MultiLineString": 2, "Polygon": 2, "MultiPolygon": 3}
MOST_FEATURES = 50_000
MOST_UNPACKED = 500_000_000  # bytes; a small zip can hold a great deal
MOST_POSITIONS = 10_000  # in the shape of one thing: Lattice takes no more
ROUGH = 10.0  # meters; a conversion that is less sure than this is said

Feature = tuple[dict[str, Any], dict[str, Any] | None]  # what is said of it, and its shape


def positions(coordinates: Any) -> Iterator[list[float]]:
    if coordinates and not isinstance(coordinates[0], list | tuple):
        yield coordinates
    else:
        for c in coordinates:
            yield from positions(c)


def bounds(shapes: list[dict[str, Any]]) -> list[float] | None:
    """West, south, east, north of all of them."""
    at = [p for s in shapes for p in positions(s["coordinates"])]
    if not at:
        return None
    return [min(p[0] for p in at), min(p[1] for p in at), max(p[0] for p in at), max(p[1] for p in at)]


def together(shapes: list[dict[str, Any]]) -> dict[str, Any]:
    """The one shape of a thing that a file has in several features, as a road in pieces. ``ValueError`` says why it has none."""
    if len(kinds := {s["type"].removeprefix("Multi") for s in shapes}) > 1:
        raise ValueError(f"it is {' and '.join(sorted(kinds))} in the same file")
    if sum(1 for s in shapes for _ in positions(s["coordinates"])) > MOST_POSITIONS:
        raise ValueError(f"it has more than {MOST_POSITIONS:,} positions: simplify it first")
    if len(shapes) == 1:
        return shapes[0]
    parts = [p for s in shapes for p in (s["coordinates"] if s["type"].startswith("Multi") else [s["coordinates"]])]
    return {"type": f"Multi{kinds.pop()}", "coordinates": parts}


class MapReader:
    """``thing`` is the property that names the thing a feature *is*, whose shape Lattice then gets. ``names`` are those that name
    others, such as what a line runs from and to. ``label`` is what people call a feature. ``system`` is the coordinate system of
    a file that doesn't say, such as ``EPSG:2277``; what a file says about itself wins."""

    version = "1"

    def __init__(
        self, thing: str | None = None, names: list[str] | None = None, label: str | None = None, system: str | None = None
    ) -> None:
        self.thing, self.names, self.label = thing, names or [], label or thing
        self.system = _system(system, "the setup") if system else None

    def read(self, content: bytes, media: str, names: Names) -> Read:
        layers = list(_shapefiles(content)) if content.startswith(b"PK") else [_geojson(content)]
        facts: list[Found] = []
        problems: list[str] = []
        shapes: dict[str, list[dict[str, Any]]] = {}
        for layer, own, features in layers:
            system = own or self.system
            if system is None:
                raise CannotRead(
                    f"{layer or 'it'} doesn't say which coordinate system it is in: name it in the setup, as `system: EPSG:...`"
                )
            to, rough = _converter(system)
            problems += [f"{layer}: {rough}" if layer else rough] if rough else []
            empty: list[int] = []
            for number, (told, shape) in enumerate(features, 1):
                if len(facts) >= MOST_FEATURES:
                    raise CannotRead(f"it has more than {MOST_FEATURES:,} features")
                if missing := [c for c in (self.thing, self.label, *self.names) if c and c not in told]:
                    raise CannotRead(f"feature {number} has no property {', '.join(dict.fromkeys(missing))}")
                if shape is None:
                    empty.append(number)
                    continue
                fact = self._fact(told, shape, to, number, layer if len(layers) > 1 else "", names)
                fact.data["system"] = system.name
                facts.append(fact)
                for said in fact.names:
                    if said.role == "thing":
                        shapes.setdefault(said.text, []).append(fact.data["geometry"])
            if empty:
                some = ", ".join(map(str, empty[:10])) + (" and more" if len(empty) > 10 else "")
                problems.append(f"{f'{layer}: ' if layer else ''}no shape that can be read in feature {some}")
        for text, own_shapes in shapes.items():
            try:
                together(own_shapes)
            except ValueError as e:
                problems.append(f"Lattice doesn't get the shape of {text}: {e}")
        return Read(facts, problems=problems)

    def _fact(
        self, told: dict[str, Any], shape: dict[str, Any], to: Callable[[Any], Any], number: int, layer: str, names: Names
    ) -> Found:
        text, said = columns_said(told, [c for c in (self.thing, *self.names) if c], names, own=self.label)
        if self.thing and (own := str(told[self.thing] or "").strip()):
            said = [Said(own, "thing"), *(s for s in said if s.text != own)]
        label = str(told[self.label] or "").strip() if self.label else ""
        spot = Spot(feature=" ".join(x for x in (layer, label or str(number)) if x))
        try:
            coordinates = _each(shape["coordinates"], DEPTH[shape["type"]], to)
        except (TypeError, ValueError, IndexError) as e:
            why = str(e) if isinstance(e, _Off) else "its coordinates aren't nested as its type needs"
            raise CannotRead(f"feature {number}: {why}") from e
        geometry = {"type": shape["type"], "coordinates": coordinates}
        own_name = next((s.text for s in said if s.role == "thing"), None)
        data = {"properties": told, "geometry": geometry, "thing": own_name}
        return Found("feature", text or f"feature {number}", spot, said, data)


class _Off(ValueError):
    """A position that is nowhere on the Earth."""


def _each(c: Any, depth: int, to: Callable[[Any], Any]) -> Any:
    if depth:
        if not isinstance(c, list | tuple) or not c:
            raise ValueError
        return [_each(x, depth - 1, to) for x in c]
    return to(c)


def _system(said: str, whose: str) -> pyproj.CRS:
    try:
        return pyproj.CRS.from_user_input(said)
    except pyproj.exceptions.CRSError as e:
        raise ValueError(f"{whose} names a coordinate system that isn't known: {said[:80]}") from e


def _converter(system: pyproj.CRS) -> tuple[Callable[[Any], list[float]], str | None]:
    """What turns a position into longitude and latitude, and a warning when that isn't sure to a few meters."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # that a better one needs a file from the network is said below, in words
        t = pyproj.Transformer.from_crs(system, "OGC:CRS84", always_xy=True)

    def to(p: Any) -> list[float]:
        lon, lat = t.transform(float(p[0]), float(p[1]))
        if not (math.isfinite(lon) and math.isfinite(lat) and abs(lon) <= 180 and abs(lat) <= 90):
            raise _Off(f"{p[0]}, {p[1]} is nowhere on the Earth in {system.name}")
        return [round(lon, 7), round(lat, 7)]  # a centimeter

    if 0 <= t.accuracy <= ROUGH:
        return to, None
    sure = f"only to {t.accuracy:g} m" if t.accuracy > 0 else "to an unknown accuracy, which can be 100 m or more"
    return to, f"converted from {system.name} {sure}"


def _geojson(content: bytes) -> tuple[str, pyproj.CRS | None, list[Feature]]:
    try:
        whole = json.loads(content.decode("utf-8-sig"))
    except (ValueError, RecursionError) as e:
        raise CannotRead("it is neither GeoJSON nor a zipped shapefile") from e
    kind = whole.get("type") if isinstance(whole, dict) else None
    if kind == "FeatureCollection" and isinstance(whole.get("features"), list):
        rows = whole["features"]
    elif kind == "Feature" or kind in DEPTH:
        rows = [whole if kind == "Feature" else {"properties": {}, "geometry": whole}]
    else:
        raise CannotRead("it is JSON, and not GeoJSON")
    system = pyproj.CRS.from_user_input("OGC:CRS84")  # what GeoJSON is in, by RFC 7946
    if isinstance(crs := whole.get("crs"), dict):  # before that, a file could say another
        try:
            system = _system(str(crs["properties"]["name"]), "it")
        except (KeyError, TypeError, ValueError) as e:
            raise CannotRead(str(e) if type(e) is ValueError else "its `crs` doesn't name a coordinate system") from e
    out: list[Feature] = []
    for f in rows:
        if not isinstance(f, dict):
            raise CannotRead("a feature in it isn't one")
        shape = f.get("geometry")
        can = isinstance(shape, dict) and shape.get("type") in DEPTH and shape.get("coordinates")
        out.append((dict(f.get("properties") or {}), shape if can else None))
    return "", system, out


def _shapefiles(content: bytes) -> Iterator[tuple[str, pyproj.CRS | None, list[Feature]]]:
    try:
        z = zipfile.ZipFile(io.BytesIO(content))
    except zipfile.BadZipFile as e:
        raise CannotRead("the zip is damaged") from e
    with z:
        if sum(i.file_size for i in z.infolist()) > MOST_UNPACKED:
            raise CannotRead(f"it unpacks to more than {MOST_UNPACKED:,} bytes")
        inside = {i.filename.lower(): i for i in z.infolist() if not i.filename.startswith("__MACOSX/")}
        layers = sorted(n for n in inside if n.endswith(".shp"))
        if not layers:
            raise CannotRead("the zip has no shapefile in it")

        def part(stem: str, ending: str) -> bytes | None:
            info = inside.get(stem + ending)
            return z.read(info) if info else None

        for name in layers:
            stem, layer = name[:-4], PurePosixPath(inside[name].filename).stem
            try:
                shp, dbf = part(stem, ".shp"), part(stem, ".dbf")
                prj, cpg = part(stem, ".prj"), part(stem, ".cpg")
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as e:  # damaged, or locked with a password
                raise CannotRead(f"{layer} can't be unpacked") from e
            if dbf is None:
                raise CannotRead(f"{layer} has no .dbf, so nothing says what its shapes are")
            try:
                system = _system(prj.decode("utf-8", "replace").strip("\x00 \r\n"), layer) if prj and prj.strip() else None
                yield layer, system, _features(shp or b"", dbf, (cpg or b"").decode("ascii", "replace").strip())
            except (shapefile.ShapefileException, struct.error, ValueError, IndexError, LookupError) as e:
                raise CannotRead(str(e) if type(e) is ValueError else f"{layer} is damaged: {type(e).__name__}") from e


def _features(shp: bytes, dbf: bytes, encoding: str) -> list[Feature]:
    try:
        "".encode(encoding or "utf-8")
    except LookupError:
        encoding = ""  # some write a number of their own there
    out: list[Feature] = []
    files = {"shp": io.BytesIO(shp), "dbf": io.BytesIO(dbf)}
    with shapefile.Reader(**files, encoding=encoding or "utf-8", encodingErrors="replace") as r:
        for one in r.iterShapeRecords():
            told = {k: v if isinstance(v, str | int | float | bool | None) else str(v) for k, v in one.record.as_dict().items()}
            told = {k: v.strip("\x00 ") if isinstance(v, str) else v for k, v in told.items()}
            try:
                shape: dict[str, Any] | None = one.shape.__geo_interface__
            except Exception:  # an empty shape, or a kind that GeoJSON has no word for: it raises whatever it likes
                shape = None
            out.append((told, shape if shape and shape["type"] in DEPTH and shape["coordinates"] else None))
    return out
