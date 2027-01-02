"""What records and documents say about one thing, as the cards that every piece offers in one shape (Relay's
docs/reference/cards.md). Whoever shows them, such as Conn, needs to know nothing about Dossier.

A table gives the cards that the site's setup says, such as open work orders, spare parts and downtime: what a row means is the
site's to say, and nothing here knows. Everything else that names the thing is on one card of documents.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from .models import CardRule, Document, DocumentRule, Fact, Setup, TableRule, glob

if TYPE_CHECKING:
    from .service import DossierService

MOST = 50  # rows in one card
FACTS = 2000  # looked at for one thing
LONG = 240  # letters of a passage
ROWS = ("row", "table_row")
Row = dict[str, Any]
Cards = dict[tuple[str, str], list[tuple[str, Row]]]  # by rank and title, each row with what it is sorted by


def _rule(setup: Setup | None, doc: Document) -> TableRule | DocumentRule | None:
    """What the site's setup says about a document, which may have changed since it was read."""
    source = next((s for s in setup.sources if s.name == doc.source), None) if setup else None
    if source is None:
        return None
    if table := next((t for t in source.tables if t.table == doc.key), None):
        return table
    return next((d for d in source.documents if glob(d.match).fullmatch(doc.key)), None)


def _said(row: dict[str, Any], column: str | None) -> str:
    value = row.get(column) if column else None
    return "" if value is None else str(value).strip()


def _short(text: str) -> str:
    return text if len(text) <= LONG else text[:LONG].rsplit(" ", 1)[0] + " …"


def _in_words(row: dict[str, Any], column: str) -> str:
    """A number says little without its column: ``priority 2``, and not ``2``."""
    value = _said(row, column)
    try:
        float(value)
    except ValueError:
        return value
    return f"{column.replace('_', ' ').strip()} {value}"


def _fits(card: CardRule, row: dict[str, Any]) -> bool:
    return all(fit.fullmatch(_said(row, column)) for column, fit in card.where.items())


def _row(card: CardRule, f: Fact, whose: str | None) -> tuple[str, Row]:
    at = _said(f.data, card.at)
    notes = [at.replace("T", " "), *(_in_words(f.data, c) for c in card.note)]
    label = ": ".join(x for x in (whose, _said(f.data, card.label)) if x)
    text = _short(_said(f.data, card.text) or f.text)
    return at, {"label": label, "text": text, "note": ", ".join(n for n in notes if n)}


def _document(f: Fact, doc: Document, more: int) -> Row:
    """A drawing says little in words, so its row opens the page with the thing on it. Anything else says what it says."""
    row: Row = {"text": doc.title, "label": doc.type}
    if f.spot.page and f.spot.box:
        row |= {"note": f"page {f.spot.page}", "to": {"kind": "page", "id": f"{f.version_id}/{f.spot.page}"}}
    else:
        place = f.spot.said()
        row["note"] = _short(f.text) + (f" ({place})" if place else "") + (f", and {more} more" if more else "")
    if doc.gone:
        row["note"] += ", which its source no longer has"
    return row


def _facts(svc: DossierService, entities: list[str], documents: Iterable[str] | None = None) -> list[Fact]:
    """What names any of these things in what documents say now."""
    out: list[Fact] = []
    for i in range(0, len(entities), 500):
        some = entities[i : i + 500]
        named = "dossier_fact_names fn JOIN dossier_names n ON n.id = fn.name_id"
        of = f"SELECT fn.fact_id FROM {named} WHERE n.entity IN ({_marks(some)})"
        where, args = [f"d.current = f.version_id AND f.id IN ({of})"], list(some)
        if documents is not None:
            ids = list(documents)
            where.append(f"d.id IN ({_marks(ids)})")
            args += ids
        out += svc.store.facts(" AND ".join(where), args, FACTS)[0]
    return out


def _marks(values: list[str]) -> str:
    return ", ".join("?" * len(values))


def about(svc: DossierService, entity: str, inside: Iterable[str] = ()) -> list[Row]:
    """The cards about a thing. ``inside`` has the things in it, for the rows about those on a card that needs somebody."""
    setups, docs = svc.store.setups(), {d.id: d for d in svc.store.documents()}
    rules = {d.id: _rule(setups.get(d.site), d) for d in docs.values()}
    found: Cards = {}
    papers: dict[tuple[str, int | None], list[Fact]] = {}
    for f in _facts(svc, [entity]):
        rule = rules[f.document_id]
        if f.kind not in ROWS or (isinstance(rule, DocumentRule) and rule.cards is None):
            drawn = f.spot.page if f.spot.box else None
            papers.setdefault((f.document_id, drawn), []).append(f)
        else:
            _put(found, rule, docs[f.document_id], f, None)
    urgent = [i for i, r in rules.items() if r and any(c.rank == "act" for c in r.cards or [])]
    within = [i for i in dict.fromkeys(inside) if i != entity]
    if urgent and within:
        here, names = {f.id for f in _facts(svc, [entity], urgent)}, set(within)
        for f in _facts(svc, within, urgent):
            if f.id not in here and f.kind in ROWS:
                whose = next((n.entity_name or n.text).rpartition("/")[2] for n in f.names if n.entity in names)
                _put(found, rules[f.document_id], docs[f.document_id], f, whose)
    out = []
    for (rank, title), rows in found.items():
        rows.sort(key=lambda r: r[0], reverse=True)
        out.append(_card(title.lower().replace(" ", "-"), title, rank, [r for _, r in rows]))
    if papers:
        said = [_document(facts[0], docs[i], len(facts) - 1) for (i, _), facts in papers.items()]
        out.append(_card("documents", "In documents", "reference", said))
    return sorted(out, key=lambda c: ("act", "know", "reference").index(c["rank"]))


def _put(found: Cards, rule: TableRule | DocumentRule | None, doc: Document, f: Fact, whose: str | None) -> None:
    """A row on the first card that it fits. With ``whose`` it is about something in the thing, which only a card that needs
    somebody has room for."""
    if rule is None or rule.cards is None:
        if rule is not None and rule.copies:  # Lattice has it, and shows it with its source
            return
        rule_cards = [CardRule(title=doc.title)]
    else:
        rule_cards = rule.cards
    card = next((c for c in rule_cards if _fits(c, f.data)), None)
    if card is not None and (whose is None or card.rank == "act"):
        found.setdefault((card.rank, card.title), []).append(_row(card, f, whose))


def _card(card: str, title: str, rank: str, rows: list[Row]) -> Row:
    full = [{k: v for k, v in r.items() if v} for r in rows]
    return {"id": card, "title": title, "rank": rank, "rows": full[:MOST], "total": len(full)}
