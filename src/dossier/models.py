"""What Dossier keeps, and what a site's setup says. Every word here is in the Ops OS glossary."""

from __future__ import annotations

import re
from typing import Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from .settings import Model, parse_duration

NameState = Literal["new", "matched", "waiting", "unknown", "not_a_thing"]
ConnectionState = Literal["new", "known", "waiting", "accepted", "refused", "open_end"]


def _patterns(v: list[str]) -> list[str]:
    for p in v:
        try:
            compiled = re.compile(p)
        except re.error as e:
            raise ValueError(f"pattern {p!r} isn't a regular expression: {e}") from e
        if compiled.match(""):
            raise ValueError(f"pattern {p!r} fits nothing at all, so it would fit everywhere")
    return v


def glob(match: str) -> re.Pattern[str]:
    """``*`` and ``?`` are anything within one folder's or file's name, and ``**`` is any folders."""
    parts = []
    for part in match.split("/"):
        if part == "**":
            parts.append("(?:[^/]+/)*")
            continue
        said = re.sub(r"\[!?[^\]]+\]|.", lambda m: _GLOB.get(m[0]) or (_one_of(m[0]) if len(m[0]) > 1 else re.escape(m[0])), part)
        parts.append(said + "/")
    pattern = "".join(parts)
    try:
        return re.compile(pattern.removesuffix("/") if not match.endswith("**") else pattern + "[^/]+", re.DOTALL)
    except re.error as e:
        raise ValueError(f"{match!r} isn't a pattern for files: {e}") from e


_GLOB = {"*": "[^/]*", "?": "[^/]"}


def _one_of(said: str) -> str:
    return (
        "["
        + ("^/" if said[1] == "!" else "")
        + said[2 if said[1] == "!" else 1 : -1].replace("\\", "\\\\").replace("[", "\\[")
        + "]"
    )


# -- a site's setup -------------------------------------------------------------------------------------------------
class NameRules(Model):
    """How the things of a site are written down, and how Lattice is asked for them."""

    patterns: list[str] = Field(description="Regular expressions for the names to look for, such as W-\\d{3}")
    scheme: str = Field(description="The identifier scheme in Lattice that has those names", examples=["element"])
    prefix: str = Field("", description="What the identifiers start with that nobody writes down, such as northfield/")
    classes: list[str] = Field(default_factory=list, description="Only suggest things of these entity classes")
    ask_from: float = Field(0.75, ge=0.5, le=1, description="How close a thing must be before a person is asked about it")

    @field_validator("patterns")
    @classmethod
    def _regex(cls, v: list[str]) -> list[str]:
        if not v:
            raise ValueError("at least one pattern")
        return _patterns(v)


class AboutRule(Model):
    """Which rows of a document are meant, and which thing they are about."""

    thing: str | None = Field(None, description="The column that names the thing a row is about")
    title: re.Pattern[str] | None = Field(
        None, description="In a document about one thing, a regular expression for the line that names it, instead of a column"
    )
    where: dict[str, re.Pattern[str]] = Field(
        default_factory=dict,
        description="Only rows whose whole values fit these regular expressions, such as {ITEM: Motor power}",
    )

    @model_validator(mode="after")
    def _about(self) -> Self:
        if (self.thing is None) == (self.title is None):
            raise ValueError("say which thing the values are about, with either `thing` or `title`")
        return self


class CopyRule(AboutRule):
    """What Lattice gets a copy of, from the rows of a table: which value is which attribute of which thing."""

    take: dict[str, list[str]] = Field(
        min_length=1, description="Each attribute in Lattice with its column, or several to put together, such as [LARGEST, UNIT]"
    )
    pictures: bool = Field(False, description="Also from scans, where a letter can be wrong")

    @field_validator("take", mode="before")
    @classmethod
    def _one_or_more(cls, v: Any) -> Any:
        return {k: [c] if isinstance(c, str) else c for k, c in v.items()} if isinstance(v, dict) else v

    @model_validator(mode="after")
    def _takes(self) -> Self:
        if lost := [k for k, columns in self.take.items() if not columns]:
            raise ValueError(f"{', '.join(lost)} has no column")
        if "geometry" in self.take:
            raise ValueError("a thing's geometry comes from a map, with the reader's `thing`")
        return self


class LimitRule(AboutRule):
    """Which columns are limits of a reading. ``thing`` may be a column with more words in it, when they name one thing."""

    reading: str | None = Field(None, description="The reading they limit, by its role in Sigint, such as level")
    reading_in: str | None = Field(None, description="Instead of `reading`, the column that says it")
    low: list[str] = Field(default_factory=list, description="Columns with a value that the reading shouldn't be below")
    high: list[str] = Field(default_factory=list, description="Columns with a value that the reading shouldn't be above")
    unit: str | None = Field(None, description="The column with the unit")

    @model_validator(mode="after")
    def _says(self) -> Self:
        if (self.reading is None) == (self.reading_in is None):
            raise ValueError("say which reading is limited, with either `reading` or `reading_in`")
        if not self.low + self.high:
            raise ValueError("name a column with a limit, under `low` or `high`")
        return self


IN_WORDS = re.compile(r"\{([^{}]+)\}")  # a column among words: every {days} days


class CardRule(Model):
    """One card on a thing's page, made of the rows about it: which rows, and what a person sees of each."""

    title: str = Field(min_length=1, description="The card's heading, in words for a person, such as Open work orders")
    rank: Literal["act", "know", "reference"] = Field(
        "reference",
        description="How soon a person needs it: act when somebody has to do something, know, or reference",
    )
    where: dict[str, re.Pattern[str]] = Field(
        default_factory=dict,
        description="Only rows whose whole values fit these regular expressions, such as {status: open}. Empty for no value",
    )
    text: str | None = Field(None, description="The column with what the row says; the whole row when left out")
    label: str | None = Field(None, description="The column that says what that is, shown over it")
    note: list[str] = Field(
        default_factory=list, description="The columns to show under it, or words with columns in them: every {days} days"
    )
    at: str | None = Field(
        None, description="The column with when it was or is due, for the newest first, and what is planned for later after it"
    )

    def columns(self) -> set[str]:
        columns = [c for n in self.note for c in IN_WORDS.findall(n) or [n]]
        return {c for c in (*self.where, self.text, self.label, self.at, *columns) if c}


CARDS = (
    "The cards that a thing's page has of the rows about it. A row is on the first one that it fits. "
    "One card with all of them when left out, and `[]` for none"
)


class DocumentRule(Model):
    """What to do with some files of a folder."""

    match: str = Field(description="Which files, such as drawings/*.pdf, or **/*.pdf for those in every folder below")
    type: str = Field(description="What people call such a document: drawing, procedure, manual")
    reader: dict[str, Any] = Field(description="The reader that turns it into facts, as {type: text}, with its options")
    copies: list[CopyRule] = Field(default_factory=list, description="What Lattice gets a copy of")
    limits: list[LimitRule] = Field(
        default_factory=list, description="Which values are limits, for Sigint to compare with its own"
    )
    cards: list[CardRule] | None = Field(None, description=CARDS)

    @field_validator("match")
    @classmethod
    def _below(cls, v: str) -> str:
        if not v or v.startswith(("/", "~")) or "\\" in v or ".." in v.split("/"):
            raise ValueError(f"{v!r} has to be files below the source's own folder, such as drawings/*.pdf")
        if {"", "."} & set(v.split("/")):
            raise ValueError(f"{v!r} has an empty part, or one that is only a dot: leave it out")
        glob(v)
        return v


class TableRule(Model):
    """One table, or view, of a database."""

    table: str = Field(pattern=r"^\w+(\.\w+)?$")
    type: str = Field(description="What people call a row of it: work order, inspection")
    title: str | None = None
    key: list[str] = Field(min_length=1, description="The columns that tell one row from another")
    columns: list[str] = Field(default_factory=list, description="Only these columns; all of them when left out")
    names: list[str] = Field(default_factory=list, description="The columns whose value names a thing")
    most: int = Field(20_000, ge=1, le=200_000, description="More rows than this and the table isn't read")
    copies: list[CopyRule] = Field(default_factory=list, description="What Lattice gets a copy of")
    limits: list[LimitRule] = Field(
        default_factory=list, description="Which values are limits, for Sigint to compare with its own"
    )
    cards: list[CardRule] | None = Field(None, description=CARDS)

    @model_validator(mode="after")
    def _shown(self) -> Self:
        for card in self.cards or []:
            if self.columns and (lost := card.columns() - set(self.columns)):
                raise ValueError(f"the card {card.title!r} needs {', '.join(sorted(lost))}, which isn't in `columns`")
        return self


class SourceRule(Model):
    """One record source: where a site's documents or tables come from. Its place is a name in the node's own file."""

    name: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]*$")
    type: str = Field(description="A plug-in of dossier.sources: folder or database")
    at: str = Field(description="The folder or database, by its name in this node's config file")
    every: str | None = Field(None, description="How often to look at it, when that is less often than the node looks")
    documents: list[DocumentRule] = Field(default_factory=list)
    tables: list[TableRule] = Field(default_factory=list)

    @field_validator("every")
    @classmethod
    def _duration(cls, v: str | None) -> str | None:
        if v is not None:
            parse_duration(v)
        return v


class ConnectionRule(Model):
    """Which relation in Lattice a line on a drawing is, from what it joins."""

    start: str = Field(description="The entity kind where the line starts")
    end: str = Field(description="The entity kind where its arrow points")
    relation: str = Field(description="The relation type in the ontology")
    backward: bool = Field(False, description="The relation points against the arrow: a well has its gas from a station")


class Setup(Model):
    """What one site has Dossier read. Sent whole over the API, and replaced whole."""

    namespace: str = Field(min_length=1, description="The namespace in Lattice with the site's things")
    exercise: bool = Field(False, description="The project isn't real")
    names: NameRules
    sources: list[SourceRule] = Field(default_factory=list)
    connections: list[ConnectionRule] = Field(default_factory=list)

    @model_validator(mode="after")
    def _once(self) -> Self:
        names = [s.name for s in self.sources]
        if len(set(names)) != len(names):
            raise ValueError("two sources have the same name")
        return self

    def stored(self) -> dict[str, Any]:
        """As it was sent, without the defaults a later release may change."""
        return self.model_dump(mode="json", exclude_unset=True)

    def holds(self) -> dict[str, list[str]]:
        return {"sources": [f"{s.name} ({s.type})" for s in self.sources], "connections": [c.relation for c in self.connections]}


class Plan(Model):
    """What sending a setup did, or would do."""

    site: str
    changed: bool
    names: dict[str, list[str]]
    warnings: list[str] = Field(default_factory=list)


# -- what is kept ---------------------------------------------------------------------------------------------------
class Spot(Model):
    """Where in a version a fact is, so that a person can look: a page and a box on it, a heading and a line, a row,
    or a feature of a map."""

    page: int | None = None
    box: tuple[float, float, float, float] | None = Field(None, description="Left, top, right, bottom, as shares of the page")
    heading: str | None = None
    line: int | None = None
    row: str | None = None
    feature: str | None = Field(None, description="A feature of a map file, by its label or its number")
    picture: bool = Field(False, description="Read from a picture, so a letter can be wrong")

    def said(self) -> str:
        parts = [f"page {self.page}" if self.page else "", f"“{self.heading}”" if self.heading else ""]
        parts += [f"line {self.line}" if self.line else "", f"row {self.row}" if self.row else ""]
        parts += [f"feature {self.feature}" if self.feature else "", "read from a picture" if self.picture else ""]
        return ", ".join(p for p in parts if p)


class Document(Model):
    """One file or one table that a site's record source has."""

    id: str
    site: str
    source: str
    key: str
    title: str
    type: str
    current: str | None = Field(None, description="The version whose facts count now")
    gone: bool = Field(False, description="The source has it no longer; what it said is kept")
    problem: str | None = Field(None, description="Why the newest version isn't the current one, or couldn't be read")
    first_seen: str
    updated: str


class Missing(Model):
    """The documents that a source had and has no longer, when they are most of what it had: more like a disk that isn't there."""

    site: str
    source: str
    documents: list[Document]
    had: int = Field(description="How many it had")


class Version(Model):
    """A document as it was at one time."""

    id: str
    document_id: str
    number: int
    sha256: str
    media: str
    state: Literal["current", "former", "held", "passed_over", "refused", "failed"]
    pages: int = 0
    facts: int = 0
    problems: list[str] = Field(default_factory=list)
    at: str
    by: str | None = None


class Candidate(Model):
    """A thing that a name could mean, as Lattice says."""

    id: str
    kind: str | None = None
    name: str | None = None
    description: str | None = None
    score: float
    why: str


class Name(Model):
    """Words in one document that name a thing, and which thing that is."""

    id: str
    document_id: str
    site: str
    text: str
    state: NameState
    entity: str | None = None
    entity_name: str | None = None
    entity_kind: str | None = None
    could_be: list[Candidate] = Field(default_factory=list)
    by: str | None = Field(None, description="The person who said so; none when Lattice was sure")
    at: str


class Fact(Model):
    """One thing a document says, with where it says it."""

    id: str
    document_id: str
    version_id: str
    site: str
    kind: str = Field(description="tag, connection, table_row, note, passage, row or feature")
    text: str
    data: dict[str, Any] = Field(default_factory=dict)
    spot: Spot
    confidence: float = 1.0
    copies: dict[str, dict[str, Any]] = Field(
        default_factory=dict, description="What Lattice gets a copy of: the attributes of each thing named here"
    )
    limits: list[dict[str, Any]] = Field(
        default_factory=list, description="The limits in it: thing, reading, way, value, unit, called"
    )
    names: list[Name] = Field(default_factory=list)
    cite: str = Field("", description="The document, its version and the spot, in words")


class Limit(Model):
    """What a document says a reading should stay below or above. It sets no alarm: Sigint shows it beside its own."""

    id: str = Field(description="Stays the same in the document's later versions")
    site: str
    namespace: str
    entity: str
    entity_name: str | None
    reading: str = Field(description="Its role in Sigint, such as level")
    way: Literal["low", "high"]
    value: float
    unit: str | None = None
    called: str = Field(description="What the document calls it, such as TRIP")
    fact_id: str
    document_id: str
    cite: str
    at: str = Field(description="When the version that says it was read")


class Layer(Model):
    """The features of one map file, as something to draw."""

    id: str = Field(description="Its document's")
    site: str
    name: str
    type: str = Field(description="What people call such a map: pipelines, leases")
    source: str
    version: int
    features: int
    bounds: list[float] | None = Field(None, description="West, south, east, north")
    gone: bool = Field(False, description="The source has the file no longer")


class Connection(Model):
    """A line on a drawing between two things, and whether Lattice has it."""

    id: str
    document_id: str
    site: str
    start: Name
    end: Name
    state: ConnectionState
    relation: str | None = Field(None, description="The relation type it is, or would be, in Lattice")
    fact_id: str | None = None
    by: str | None = None
    at: str
