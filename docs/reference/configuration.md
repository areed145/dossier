# Configuration

One YAML file per node (`--config` or `$DOSSIER_CONFIG`), then `DOSSIER_*` environment variables.
`examples/dossier.local.yaml` is an example.

| Key | Default | Means |
|---|---|---|
| `site` | `local` | The site events are published from |
| `store` | `sqlite:///dossier.db` | Where the facts are: `sqlite:///path`, `postgresql://…`, or `memory` |
| `files` | `dossier-files` | The folder for Dossier's own copy of every version |
| `folders` | none | Folders that a setup may name, each with its path |
| `databases` | none | Databases that a setup may name, each with its URL, or `${NAME}` |
| `every` | `5m` | How often every source is looked at |
| `keep` | 10 | How many versions of each document to keep |
| `keep_events` | `30d` | How long an event that was sent to Relay stays in Dossier's outbox |
| `largest` | 50000000 | A file with more bytes isn't read |
| `memory_mb` | 3000 | Reading one file may take this much memory. A scan of A4 takes 1400, one of a large drawing up to 2700, and other files a few hundred. `0` reads in Dossier's own process, with no limit |
| `seconds` | 3600 | Reading one file may take this long. The others wait for it |
| `lattice` | none | `{url, token, timeout, source}`. Without it every name waits. `source` is `dossier`: what a record source called `cmms` says is `dossier.cmms` in Lattice |
| `http` | port 8106 | `{host, port, token}`. Without a token, only the computer it runs on can reach it, whatever `host` says |
| `relay` | off | `{enabled, kinds}` |
| `nats` | `nats://127.0.0.1:4222` | `{servers, creds, user, password, token}` |

`${NAME}` reads the environment, and has to be the whole value.

| Variable | Sets |
|---|---|
| `DOSSIER_CONFIG` | The config file |
| `DOSSIER_SITE`, `DOSSIER_STORE`, `DOSSIER_FILES`, `DOSSIER_PORT`, `DOSSIER_TOKEN` | `site`, `store`, `files`, `http.port`, `http.token` |
| `DOSSIER_NATS_URL` | `nats.servers`, and turns `relay.enabled` on |
| `DOSSIER_NATS_USER`, `DOSSIER_NATS_PASSWORD`, `DOSSIER_NATS_CREDS` | `nats.user`, `nats.password`, `nats.creds` |

## A site's setup

Sent whole to `PUT /api/setups/<site>`.

| Key | Means |
|---|---|
| `namespace` | The namespace in Lattice with the site's things. To change it, take the site down first, so that Lattice's copies are taken back |
| `exercise` | The project isn't real. It can't share a namespace with one that is |
| `names.patterns` | Regular expressions for the names to look for |
| `names.scheme`, `names.prefix` | The identifier scheme in Lattice, and what identifiers start with that nobody writes down |
| `names.classes` | Suggest only things of these entity classes |
| `names.ask_from` | How close a thing must be before a person is asked (0.75) |
| `sources` | `{name, type, at, documents or tables, every}`. `type` is `folder` or `database`; `at` is its name in the node's file; `every`, such as `1d`, looks at it less often than the node looks |
| `documents` | For a folder: `{match, type, reader, copies, limits}`. `match` is `*` within one name, and `**/` for any folders. The first rule that fits a file has it |
| `tables` | For a database: `{table, type, title, key, columns, names, most, copies, limits}` |
| `copies` | [What Lattice gets a copy of](../explanation/copies.md), as a list of `{thing or title, where, take, pictures}` |
| `limits` | [Which values are limits](../explanation/limits.md), as a list of `{thing or title, where, reading or reading_in, low, high, unit}` |
| `connections` | `{start, end, relation, backward}`: which relation a line is, from the kinds it joins |

### What is copied to Lattice

| Key of a rule in `copies` | Means |
|---|---|
| `thing` | The column that names the thing a row is about |
| `title` | Instead of `thing`, for a document about one thing: a regular expression for the line that names it |
| `where` | Only rows whose whole values fit these regular expressions, such as `{ITEM: Motor power}` |
| `take` | Lattice's attribute with its column, such as `{serial_number: serial}`. A list of columns is put together, such as `[LARGEST, UNIT]` |
| `pictures` | `true` to copy from scans too, where a letter can be wrong |

It works on the rows of tables, and on the features of a map by their properties.

### Which values are limits

| Key of a rule in `limits` | Means |
|---|---|
| `thing`, `title`, `where` | As above. `thing` may be a column with more words in it, such as "Level of SWD, high", when they have one name |
| `reading` | The reading that is limited, by its role in Sigint, such as `level` |
| `reading_in` | Instead of `reading`, the column that says it |
| `low`, `high` | Columns with a value that the reading shouldn't be below, or above |
| `unit` | The column with the unit |

## Readers

| `type` | Reads | Options |
|---|---|---|
| `drawing` | A PDF from a drawing program, or a [scan](../explanation/scans.md) of a drawing without its connections | `through`: patterns for what sits in a line, such as valves. `instruments`: patterns for instrument tags. `lines`: patterns for line numbers |
| `text` | Markdown, plain text, Word (`.docx`), PDF, and PNG, JPEG and TIFF pictures. See [Reading Word files](../explanation/office.md#word) and [scans](../explanation/scans.md) | None |
| `map` | GeoJSON, and a zipped shapefile. See [Reading map files](../explanation/maps.md) | `thing`: the property that names the thing a feature is. `names`: the properties that name other things. `label`: what people call a feature. `system`: the coordinate system of a file that doesn't say, such as `EPSG:2277` |
| `rows` | Excel (`.xlsx`, `.xlsm`) and CSV. See [Reading spreadsheets](../explanation/office.md#excel-and-csv). A database's tables use it by themselves | `key`: the columns that tell one row from another; without it, a row goes by its number. `names`: the columns that name a thing. `sheet`: one sheet of an Excel file, or a list of sheets with the same columns; without it, the first. `delimiter`: what parts a CSV file's columns, when Dossier can't tell |
