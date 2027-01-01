<p align="center">
  <img src="docs/assets/logo.svg" alt="Dossier" width="96">
</p>

<h1 align="center">Dossier</h1>

<p align="center">What documents and other systems say, and where they say it.</p>

A drawing says that a tank trips at 95 %. A procedure says what to check before the pump starts. A maintenance system
says that its strainer was blocked in September. Dossier reads such sources, copies down what each one says as **facts**,
and keeps for each fact the place to look it up: the page and the box on it, the heading and the line, or the row.

- **Sources:** folders of drawings and documents, and tables of SQLite and Postgres databases. Dossier only reads them.
- **Readers:** drawings (what is joined to what, tables, notes), text (sections of a PDF, a scan, a Word file or Markdown), maps
  (GeoJSON and shapefiles) and rows (Excel, CSV and database tables).
- **Names:** Lattice says which thing a name in a document is. Where it can't be sure, a person does, once.
- **Versions:** a changed document is a new version, and what it no longer says is no longer found. One that suddenly says
  far less waits for a person.
- **An HTTP API, a read-only MCP server for agents, a web page and a command line.**

No language model is used, and nothing is sent anywhere. The text on a scanned page is recognized on the same computer, and each fact
from it says that it was read from a picture.

## The guiding principle

> **Dossier owns what documents and other systems say, and where they say it.** **It owns nothing about whether it is
> true, which thing is meant, or what to do about it.**

See [Principle and scope](docs/explanation/scope.md).

## Part of Ops OS

Dossier is one of the eight pieces of **Ops OS**, a small operating system of services where each piece owns one
question:

| Piece | Owns |
|---|---|
| [Lattice](https://areed145.github.io/lattice/) | What things exist, which records are the same thing, and how they connect |
| [Relay](https://areed145.github.io/relay/) | How the pieces reach each other: events on NATS, requests over HTTP |
| [Sigint](https://areed145.github.io/sigint/) | What's normal, what changed, why, and what comes next |
| [Dispatch](https://areed145.github.io/dispatch/) | Who does what about it, and by when |
| [Helm](https://areed145.github.io/helm/) | Changing the world safely, with approvals, interlocks, limits and a record of every command |
| [Seer](https://areed145.github.io/seer/) | Reasoning over the other pieces, and memory of lessons |
| **Dossier** (this one) | What documents and other systems say, and where they say it |
| [Conn](https://areed145.github.io/conn/) | One screen over all of it |

The pieces connect through Relay, with events on NATS and requests over HTTP, never by importing each other's code.
Lattice ids are the only keys they share.

How they work together, with one alert followed end to end: [Ops OS architecture](https://areed145.github.io/relay/ops-os/).

Dossier asks Lattice which thing a name is, and tells it what a person settled. It publishes what it read as
`records.<site>.*`, and Seer can search it over MCP. It writes to no system that it reads.

## Quick start

```bash
pip install "ops-dossier @ git+https://github.com/areed145/dossier"
dossier demo        # http://localhost:8106: a made-up oilfield's drawing, procedure and work orders
```

## Docs

- **Tutorials:** [Getting started](docs/tutorials/index.md)
- **How-to guides:** [Set a site up](docs/how-to/set-a-site-up.md) · [Settle what is open](docs/how-to/settle-what-is-open.md) · [Add a reader or a source](docs/how-to/add-a-reader.md)
- **Reference:** [Web page](docs/reference/web.md) · [Command line](docs/reference/cli.md) · [Configuration](docs/reference/configuration.md) · [HTTP API](docs/reference/api.md) · [MCP server](docs/reference/mcp.md) · [Events on Relay](docs/reference/events.md)
- **Explanation:** [Principle and scope](docs/explanation/scope.md) · [Documents, versions and facts](docs/explanation/facts.md) · [Names and things](docs/explanation/names.md) · [Reading drawings](docs/explanation/drawings.md)
- **Project:** [Plan](docs/project/plan.md) · [Roadmap](docs/project/roadmap.md) · [Gaps](docs/project/gaps.md)

## Development

```bash
make install
make check
```

The tests need no other piece running: `src/dossier/demo.py` has a stand-in for Lattice.
