<div class="hero" markdown>

<p class="hero-eyebrow"><a href="#ops-os">Part of Ops OS</a></p>

![Dossier logo](assets/logo.svg){ .hero-logo }

# Dossier

<p class="hero-tag">What documents and other systems say, and where they say it.</p>

</div>

<div class="principle" markdown>

**Dossier owns what documents and other systems say, and where they say it.** **It owns nothing about whether it is
true, which thing is meant, or what to do about it.**

[The guiding principle and what's in scope](explanation/scope.md)

</div>

A drawing says that a tank trips at 95 %. A procedure says what to check before the pump starts. A maintenance system
says that its strainer was blocked in September. Dossier reads such sources, copies down what each one says as **facts**,
and keeps for each fact the place to look it up: the page and the box on it, the heading and the line, or the row.

<div class="grid cards" markdown>

-   :material-file-document-outline: **Facts with their place**

    ---

    Every fact says which document, which version, and where in it.

    [Documents, versions and facts](explanation/facts.md)

-   :material-vector-polyline: **Drawings, read exactly**

    ---

    What a line joins, and through which valve, from the drawing's own geometry.

    [Reading drawings](explanation/drawings.md)

-   :material-tag-check-outline: **Tied to real things**

    ---

    Lattice says which thing a name is, and a person settles what is unsure.

    [Names and things](explanation/names.md)

-   :material-robot-outline: **Open to agents**

    ---

    Agents search and cite over MCP. They settle nothing.

    [MCP server](reference/mcp.md)

</div>

## Quick start

```bash
pip install "ops-dossier @ git+https://github.com/areed145/dossier"
dossier demo        # http://localhost:8106: a made-up oilfield's drawing, procedure and work orders
```

## Part of Ops OS { #ops-os }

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
