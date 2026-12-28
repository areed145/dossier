# Reading map files

A map file has **features**: a point, a line or an area, each with a few properties. The `map` reader reads GeoJSON and zipped
shapefiles. Each feature is one fact, and its shape is kept in longitude and latitude (WGS 84).

## Which coordinate system

A shapefile is often in feet of a state plane, and its `.prj` says so. What a file says about itself is used. GeoJSON that says
nothing is in longitude and latitude, as its standard has it.

**A shapefile without a `.prj` isn't read** until the setup names its system, as `system: EPSG:2277`. The numbers alone can't
tell: in the wrong system a pipeline lands in the next county, and looks right.

Some old systems can't be converted well without tables that Dossier doesn't have. NAD 27 can be 100 m off. The version then
says so.

## A feature that is a thing, and one that isn't

- **It is a thing** when the setup names the property that has its name (`thing`). The name is matched like any other. Once it
  is, Lattice gets the shape as the thing's `geometry`, in Dossier's own record, with the date it was read. It goes when no
  map says it now. Another source's shape stays beside it, and
  Lattice lists that they differ. Say in the ontology's `source_priority` which one it shows.
- **It isn't one** when nobody keeps it in Lattice: a road, a lease line, a taxiway. It stays here, on its **layer**. The names of
  things in its properties, such as what a line runs from and to, are matched all the same. Its own
  name (`label`) isn't looked at for others: taxiway A1 has nothing to do with gate A1.

`GET /api/layers` has every map file as a layer, and `GET /api/layers/<id>` its features, for Conn to draw. Dossier draws no map.
