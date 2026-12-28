"""Map files: read from any coordinate system, matched like other names, their shapes sent to Lattice, served as layers."""

from __future__ import annotations

import io
import json
import zipfile

import pyproj
import pytest
import shapefile

from dossier.demo import sample_setup
from dossier.models import Setup
from dossier.readers import CannotRead, Names, build_reader

NAMES = Names(sample_setup().names.patterns)
FEET = 2277  # Texas Central, in US survey feet
AT = [-103.5841, 31.8135]


def feature(shape: dict | None, **properties) -> dict:
    return {"type": "Feature", "properties": properties, "geometry": shape}


def point(lon=AT[0], lat=AT[1]) -> dict:
    return {"type": "Point", "coordinates": [lon, lat]}


def line(*at) -> dict:
    return {"type": "LineString", "coordinates": [list(p) for p in at]}


def geojson(*features, **more) -> bytes:
    return json.dumps({"type": "FeatureCollection", "features": list(features)} | more).encode()


def zipped(epsg: int | None = FEET, name: str = "wells", encoding: str = "utf-8", rows=(("W-101", AT),), more=()) -> bytes:
    """A zipped shapefile of points, which says its system unless ``epsg`` is None."""
    parts = {x: io.BytesIO() for x in ("shp", "shx", "dbf")}
    to = pyproj.Transformer.from_crs(4326, epsg or FEET, always_xy=True)
    with shapefile.Writer(**parts, shapeType=shapefile.POINT, encoding=encoding) as w:
        w.field("WELL", "C", 40)
        for well, at in rows:
            w.point(*to.transform(*at)) if at else w.null()
            w.record(well)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for x, data in parts.items():
            z.writestr(f"{name}.{x}", data.getvalue())
        if epsg:
            z.writestr(f"{name}.prj", pyproj.CRS.from_epsg(epsg).to_wkt("WKT1_ESRI"))
        for file, data in more:
            z.writestr(file, data)
    return out.getvalue()


def read(content: bytes, **options):
    return build_reader({"type": "map"} | options).read(content, "application/octet-stream", NAMES)


# -- the reader -----------------------------------------------------------------------------------------------------
def test_geojson_is_read_as_it_is():
    got = read(
        geojson(feature(line(AT, [-103.6, 31.8]), name="WL-1", to="SWD", note="ties in at W-101")), label="name", names=["to"]
    )
    [f] = got.facts
    assert (f.kind, f.text) == ("feature", "name: WL-1; to: SWD; note: ties in at W-101")
    assert f.data["geometry"] == line(AT, [-103.6, 31.8]) and f.spot.said() == "feature WL-1"
    assert [(n.text, n.role) for n in f.names] == [("SWD", "about"), ("W-101", "about")] and not got.problems


def test_the_own_name_of_a_feature_is_not_a_mention():
    got = read(geojson(feature(point(), name="Road to W-101", by="W-102")), label="name")
    assert [n.text for n in got.facts[0].names] == ["W-102"]


def test_a_shapefile_in_feet_lands_where_it_belongs():
    got = read(zipped(), thing="WELL")
    [f] = got.facts
    assert f.data["geometry"]["coordinates"] == pytest.approx(AT, abs=1e-6)
    assert [(n.text, n.role) for n in f.names] == [("W-101", "thing")] and "Texas Central" in f.data["system"]


def test_a_file_that_does_not_say_its_system_waits_for_someone_to():
    with pytest.raises(CannotRead, match="wells doesn't say which coordinate system"):
        read(zipped(None))
    [f] = read(zipped(None), system="EPSG:2277").facts
    assert f.data["geometry"]["coordinates"] == pytest.approx(AT, abs=1e-6)


def test_what_a_file_says_of_itself_wins():
    [f] = read(zipped(), system="EPSG:32613").facts
    assert f.data["geometry"]["coordinates"] == pytest.approx(AT, abs=1e-6)


def test_an_old_geojson_can_say_another_system():
    x, y = pyproj.Transformer.from_crs(4326, 3857, always_xy=True).transform(*AT)
    crs = {"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::3857"}}
    [f] = read(geojson(feature(point(x, y)), crs=crs)).facts
    assert f.data["geometry"]["coordinates"] == pytest.approx(AT, abs=1e-6)
    with pytest.raises(CannotRead, match="nowhere on the Earth"):
        read(geojson(feature(point(x, y))))
    with pytest.raises(CannotRead, match="isn't known"):
        read(geojson(feature(point()), crs={"type": "name", "properties": {"name": "local grid"}}))


def test_a_conversion_that_is_not_sure_says_so():
    [problem] = read(zipped(26714)).problems  # NAD 27, without the grid that a good conversion needs
    assert "NAD27" in problem and "unknown accuracy" in problem


def test_shapes_that_are_missing_or_strange_are_told():
    whole = {"type": "GeometryCollection", "geometries": [point()]}
    got = read(geojson(feature(point(), name="a"), feature(None, name="b"), feature(whole, name="c")))
    assert len(got.facts) == 1 and got.problems == ["no shape that can be read in feature 2, 3"]
    got = read(zipped(rows=(("W-101", AT), ("W-102", None))))
    assert len(got.facts) == 1 and got.problems == ["wells: no shape that can be read in feature 2"]


def test_every_shapefile_in_a_zip_is_read():
    with zipfile.ZipFile(io.BytesIO(zipped(name="pads"))) as other:
        got = read(zipped(more=[(n, other.read(n)) for n in other.namelist()]), label="WELL")
    assert [f.spot.feature for f in got.facts] == ["pads W-101", "wells W-101"]


def test_letters_of_another_code_page():
    rows = (("Pozo Peñón", AT),)
    [f] = read(zipped(rows=rows, encoding="latin-1", more=[("wells.cpg", "ISO-8859-1")])).facts
    assert f.text == "WELL: Pozo Peñón"


@pytest.mark.parametrize(
    ("content", "why"),
    [
        (b"<kml/>", "neither GeoJSON nor"),
        (b'{"a": 1}', "not GeoJSON"),
        (b"PK not really", "damaged"),
        (geojson(feature({"type": "LineString", "coordinates": [1, 2]})), "aren't nested"),
        (geojson(feature(point(200, 10))), "nowhere on the Earth"),
    ],
)
def test_a_file_that_is_no_map_says_why(content, why):
    with pytest.raises(CannotRead, match=why):
        read(content)


def test_a_zip_without_a_shapefile_or_its_table():
    def pack(**files) -> bytes:
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            for name, data in files.items():
                z.writestr(name.replace("_", "."), data)
        return out.getvalue()

    with pytest.raises(CannotRead, match="no shapefile"):
        read(pack(readme_txt=b"x"))
    with pytest.raises(CannotRead, match=r"no \.dbf"):
        read(pack(a_shp=b"x"))
    with pytest.raises(CannotRead, match="a is damaged"):
        read(pack(a_shp=b"x", a_dbf=b"y"))


def test_a_column_that_is_not_there_and_a_system_that_is_unknown():
    with pytest.raises(CannotRead, match="feature 1 has no property tag"):
        read(geojson(feature(point(), name="a")), thing="tag")
    with pytest.raises(ValueError, match="isn't known"):
        build_reader({"type": "map", "system": "EPSG:0"})


# -- from the file to Lattice and the map -----------------------------------------------------------------------------
@pytest.fixture
def field(svc, tmp_path, lattice):
    """The site with one map of its own; ``put`` writes it."""
    folder = tmp_path / "documents" / "maps"
    folder.mkdir()
    rule = {"match": "maps/*", "type": "survey", "reader": {"type": "map", "thing": "tag"}}
    source = {"name": "maps", "type": "folder", "at": "northfield", "documents": [rule]}
    svc.set_up("northfield", Setup.model_validate(sample_setup().stored() | {"sources": [source]}), "test")
    svc.put = lambda *features: (folder / "wells.geojson").write_bytes(geojson(*features))
    return svc


RECORD = "dossier.maps:northfield/maps/maps/wells.geojson#"


def shapes(lattice) -> dict:
    return {ref.removeprefix(RECORD): (lattice.records[ref], a.get("geometry")) for ref, a in lattice.attributes.items()}


async def test_a_thing_gets_its_shape_and_loses_it(field, lattice):
    field.put(feature(point(), tag="W-101"), feature(point(), tag="W-102"), feature(point(), tag="W-999"))
    assert (await field.look())["away"] == {}
    assert shapes(lattice) == {"W-101": ("lt-W-101", point()), "W-102": ("lt-W-102", point())}  # Lattice has no W-999
    field.put(feature(point(-103.6), tag="W-101"), feature(point(), tag="W-999"))
    await field.look()
    assert shapes(lattice) == {"W-101": ("lt-W-101", point(-103.6))}


async def test_a_shape_that_is_not_new_is_not_sent_again(field, lattice):
    field.put(feature(point(), tag="W-101"))
    await field.look()
    lattice.attributes.clear()
    await field.look()
    assert not lattice.attributes


async def test_an_unsure_shape_waits_for_a_person_and_can_be_taken_back(field, lattice):
    field.put(feature(point(), tag="SWD PUMP"))
    await field.look()
    assert not lattice.attributes
    [n] = field.store.names(states=["waiting"])
    for _ in range(2):  # saying the same again loses nothing
        await field.decide_name(n.id, "lt-SWD-P", "Sam")
        assert shapes(lattice) == {"SWD PUMP": ("lt-SWD-P", point())}
    await field.decide_name(n.id, None, "Sam")
    assert not lattice.attributes and not lattice.decisions


async def test_a_name_that_a_person_settled_outlives_its_shape(field, lattice):
    field.put(feature(point(), tag="SWD PUMP"), feature(line(AT, AT), tag="W-101"))
    await field.look()
    [n] = field.store.names(states=["waiting"])
    await field.decide_name(n.id, "lt-SWD-P", "Sam")
    field.put(feature(point(), tag="SWD PUMP"), feature(line(AT, AT), tag="SWD PUMP"))  # no one shape now
    await field.look()
    assert shapes(lattice) == {"SWD PUMP": ("lt-SWD-P", None)}
    [doc] = field.store.documents()
    assert "LineString and Point" in field.store.version(doc.current).problems[0]


async def test_a_road_in_pieces_is_one_shape(field, lattice):
    a, b = line(AT, [-103.6, 31.8]), line([-103.6, 31.8], [-103.7, 31.8])
    field.put(feature(a, tag="W-101"), feature(b, tag="W-101"))
    await field.look()
    assert shapes(lattice)["W-101"][1] == {"type": "MultiLineString", "coordinates": [a["coordinates"], b["coordinates"]]}


async def test_lattice_away_sends_the_shape_later(field, lattice):
    field.put(feature(point(), tag="W-101"))
    lattice.away = True
    assert "lattice" in (await field.look())["away"]
    lattice.away = False
    await field.look()
    assert shapes(lattice) == {"W-101": ("lt-W-101", point())}


async def test_layers(field, api):
    field.put(feature(point(), tag="W-101", depth=9), feature(line(AT, [-103.6, 31.9]), tag="W-999"))
    await field.look()
    got = api.get("/api/layers", params={"project": "field"}).json()
    [layer] = got["items"]
    assert got["total"] == 1 and layer["bounds"] == [-103.6, 31.8135, -103.5841, 31.9]
    assert (layer["name"], layer["type"], layer["version"], layer["features"]) == ("wells", "survey", 1, 2)
    drawn = api.get(f"/api/layers/{layer['id']}").json()
    one, two = (f["properties"] for f in drawn["features"])
    assert drawn["type"] == "FeatureCollection" and drawn["features"][0]["geometry"] == point()
    assert (one["entity"], one["depth"], one["cite"]) == ("lt-W-101", 9, "wells, version 1, feature W-101")
    assert "entity" not in two and api.get(f"/api/facts/{two['fact_id']}").json()["text"] == "tag: W-999"
    assert api.get("/api/layers", params={"project": "other"}).json()["total"] == 0
    assert api.get("/api/layers/doc_nothing").status_code == 404
