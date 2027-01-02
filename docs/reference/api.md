# HTTP API

Served by `dossier serve`, by default on port 8106. The OpenAPI page of a running node is at `/docs`.

Every route here needs `Authorization: Bearer <token>` when the node has one. Lists of what was read are
`{"items": [...], "total": n}`, with `limit` (up to 1000) and `offset`. `project` is a name from `GET /api/projects`.

| Route | Takes | Does |
|---|---|---|
| `GET /api/info` |  | What this node is. |
| `GET /api/projects` |  | The projects Dossier reads for. |
| `GET /api/setups` |  | What each site has Dossier read. |
| `GET /api/setups/{site}` |  | What one site has Dossier read. |
| `PUT /api/setups/{site}` | A site's [setup](configuration.md#a-sites-setup) | Set a site up. In place of what the site had. The same setup again changes nothing; `dry_run` only checks it. Query: `by`, `dry_run`. |
| `DELETE /api/setups/{site}` |  | Stop reading for a site. What was read is kept, as documents that are gone, and Lattice's copies are taken back. Query: `by`. |
| `POST /api/look` |  | Look at the sources now. Query: `site`. |
| `GET /api/missing` |  | Sources that lost more than half of their documents at once: `site`, `source`, `documents` and `had`, how many it had. Query: `project`. |
| `POST /api/missing/{site}/{source}/decide` | `{by}` | Say that those are gone, and not just out of reach. |
| `GET /api/documents` |  | Every document and table. Query: `q`, `type`, `project`, `limit`, `offset`. |
| `GET /api/documents/{document_id}` |  | One document with its versions. |
| `GET /api/documents/{document_id}/changes` |  | What the newest version says that the last didn't. |
| `GET /api/versions/{version_id}/file` |  | The version itself, as it came. |
| `GET /api/versions/{version_id}/pages/{page}` |  | One page of a PDF or a picture file, as a picture. |
| `POST /api/versions/{version_id}/decide` | `{let_through, by}` | Let a held version through, or refuse it. |
| `GET /api/facts` |  | What documents say. Each with its place in the document, and the things it names. `copied=true` has those that Lattice gets a copy of. Query: `q`, `entity`, `document`, `version`, `kind`, `type`, `copied`, `project`, `site`, `limit`, `offset`. |
| `GET /api/facts/{fact_id}` |  | One fact. |
| `GET /api/limits` |  | The [limits](../explanation/limits.md) that documents give: `id`, `entity`, `reading`, `way` (`low` or `high`), `value`, `unit`, `called`, `cite`, `fact_id` and more. Query: `project`, `entity`, `limit`, `offset`. |
| `GET /api/cards` |  | What to show about one thing (`entity`), as the [cards](https://areed145.github.io/relay/reference/cards/) that every piece offers in one shape: those that [the site's setup](configuration.md#the-cards-of-a-thing) makes of its tables, and the documents that name it. `inside` (repeatable) has the things in it, for the cards of rank `act`. |
| `GET /api/layers` |  | The map files, each as a layer to draw: `id`, `site`, `name`, `type`, `source`, `version`, `features` (how many), `bounds` (west, south, east, north) and `gone`. Query: `project`. |
| `GET /api/layers/{layer_id}` |  | One layer, as a GeoJSON FeatureCollection in longitude and latitude (WGS 84). Each feature's `properties` are its file's, with `fact_id`, `cite`, `names` (each `text` and `entity`) and, when it is a thing that Lattice has, `entity`. |
| `GET /api/names` |  | Names in documents, and which thing each is. `state=waiting` has those that need a person. Query: `state`, `document`, `project`, `limit`, `offset`. |
| `POST /api/names/{name_id}/decide` | `{entity, by, why}` | Say which thing a name is. |
| `GET /api/connections` |  | What drawings join, and whether Lattice has it. Query: `state`, `document`, `project`, `limit`, `offset`. |
| `POST /api/connections/{connection_id}/decide` | `{accept, by, relation}` | Accept or refuse a connection. Accepted, it becomes a relation in Lattice. |

Without a token: `GET /healthz`, with how many places can't be reached (`away`), `GET /readyz`, and the page at `/web`. Which
places, and why, is in `GET /api/info`.

## Errors

| Status | When |
|---|---|
| 401 | The token is missing or wrong |
| 403 | An agent or service tried to settle something |
| 404 | There is no such thing |
| 409 | It can't be done as things are now, such as letting a version through that isn't held |
| 422 | The request or the setup is wrong, or Lattice refused. `detail` says why |
| 502 | Lattice doesn't answer, so nothing was decided |

## A fact

```json
{"id": "fact_…", "document_id": "doc_…", "version_id": "ver_…", "site": "northfield", "kind": "table_row",
 "text": "TAG: LT-301; SERVICE: Level of SWD, high; ALARM: 85; TRIP: 95; UNIT: %",
 "data": {"TAG": "LT-301", "ALARM": "85", "TRIP": "95"},
 "spot": {"page": 1, "box": [0.62, 0.72, 0.93, 0.74]}, "confidence": 1.0,
 "names": [{"text": "SWD", "state": "matched", "entity": "lt-…", "entity_name": "northfield/SWD"}],
 "cite": "NF-PID-003, version 1, page 1"}
```

`box` is left, top, right and bottom, as shares of the page. `spot.picture` is true when the fact was read from a picture,
and then `cite` ends with that. `copies` has what of the fact [Lattice gets a copy of](../explanation/copies.md), as `{name: {attribute: value}}`,
and `limits` the [limits](../explanation/limits.md) in it.
