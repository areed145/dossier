# Changelog

The format is [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and versions follow
[Semantic Versioning](https://semver.org/).

## Unreleased

### Added

- Folders of drawings and documents, and tables of SQLite and Postgres databases, read into facts that say where they are from.
- Names in facts matched with things in Lattice, and a page where a person settles what is unsure.
- Map files, as GeoJSON or zipped shapefiles in any coordinate system. The shape of a matched thing goes to Lattice, and every map is a layer at
  `GET /api/layers` for Conn to draw (areed145/relay#586).
- On a card, what is late or due comes before what is planned for later, and a site's setup gives the words around a number, such as `every {days} days` (#24).
- The roadmap says that Dossier runs at the lake house for the two exercise sites (areed145/relay#708).
- Excel and CSV files, one fact for each row, with the sheet and the row it is from (areed145/relay#608).
- Word files, by their headings, with the step numbers that Word shows and their tables row by row (areed145/relay#609).
- Scanned pages and pictures, recognized on the same computer by RapidOCR (the extra `scan`). What comes from a picture says so in its place, and a scanned
  drawing has no connections (areed145/relay#621).
- A thing's maker, serial number, rating and whatever else a site's setup names under `copies` go to Lattice, with their source and date, and are taken away when no
  document says them. What Dossier tells Lattice is now under the record source it is from, such as `dossier.cmms`, so that the ontology can say whose word
  goes first (areed145/relay#596).
- The limits that a document gives for a reading, such as a trip setting on a drawing, at `GET /api/limits` and in the MCP tool `list_limits`, for Sigint to
  show beside its own (areed145/relay#591).
- `GET /api/cards?entity=` says what records and documents say about one thing (areed145/relay#841), as the cards that every piece offers in one shape. A
  table's `cards` in a site's setup say which there are, such as open work orders, spare parts and downtime, and which of its columns a person sees.
- Connections on drawings, compared with Lattice's relations and added there when a person accepts them.
- `deploy/` runs Dossier beside the other pieces, as a Compose project of its own with a limit on memory. The image's extras are a build argument,
  `EXTRAS`: without `scan` it is 400 MB smaller.
- The HTTP API, a read-only MCP server, events on Relay as `records.<site>.*`, a command line and a demo.
- `dossier recognize` puts the text on a scan behind its picture, once, for a Dossier without the extra `scan` to read. A scanned drawing with text behind it
  is now read as the scan it is, with its tables, and says that it has no connections (areed145/dossier#25).
- Files are read, and pages drawn, in a process of their own with a limit on memory and time (`memory_mb`, `seconds`). A file that takes too much is one that
  can't be read, and no longer ends Dossier.
- When more than half of a source's documents are missing at once, they count until a person says that they are gone (`GET /api/missing`). A document that
  comes back is told as `records.document.back`.
- A source can be looked at less often than the others (`every`).
- A logo in the family of the other pieces, drawn by `branding/make_logo.py`.
- Pictures of the web page in its reference page and in Getting started.
- Dossier's file for the lake names the made-up offshore field's documents and records (#22).

### Fixed

- Many pages asked for at once no longer crash the PDF library, and a large manual or drawing no longer takes gigabytes.
- One file, source or site that fails no longer stops the look at the others.
- Lattice's copies and Sigint's limits are taken back when a source or a site is taken out of the setup, or a site moves to another namespace.
- An older held version can't replace a newer one, and a look can't undo what a person decides while it runs.
- A column of a database that isn't there is said, where SQLite answered with the column's name.
- The outbox goes on after a database error, and sends each event with its own id and time.
- Reading no longer waits while a large table is written.

### Security

- Without a token, only the computer Dossier runs on can reach it.
- The web page runs no script but its own, whatever an address or a document has in it.
- `GET /healthz` and `GET /readyz` no longer name sources or folders.
- An agent can't settle a name by writing `Agent:` or a space before it.
