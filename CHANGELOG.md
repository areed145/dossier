# Changelog

The format is [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- Folders of drawings and documents, and tables of SQLite and Postgres databases, read into facts that say where they are from.
- Names in facts matched with things in Lattice, and a page where a person settles what is unsure.
- Map files, as GeoJSON or zipped shapefiles in any coordinate system. The shape of a matched thing goes to Lattice, and every map is a layer at
  `GET /api/layers` for Conn to draw (areed145/relay#586).
- Excel and CSV files, one fact for each row, with the sheet and the row it is from (areed145/relay#608).
- Word files, by their headings, with the step numbers that Word shows and their tables row by row (areed145/relay#609).
- Scanned pages and pictures, recognized on the same computer by RapidOCR (the extra `scan`). What comes from a picture says so in its place, and a scanned
  drawing has no connections (areed145/relay#621).
- A thing's maker, serial number, rating and whatever else a site's setup names under `copies` go to Lattice, with their source and date, and are taken away when no
  document says them. What Dossier tells Lattice is now under the record source it is from, such as `dossier.cmms`, so that the ontology can say whose word
  goes first (areed145/relay#596).
- The limits that a document gives for a reading, such as a trip setting on a drawing, at `GET /api/limits` and in the MCP tool `list_limits`, for Sigint to
  show beside its own (areed145/relay#591).
- Connections on drawings, compared with Lattice's relations and added there when a person accepts them.
- The HTTP API, a read-only MCP server, events on Relay as `records.<site>.*`, a command line and a demo.
- A logo in the family of the other pieces, drawn by `branding/make_logo.py`.
- Pictures of the web page in its reference page and in Getting started.
