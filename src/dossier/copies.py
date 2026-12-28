"""Which of the things that a document says Lattice gets a copy of, such as a pump's maker and serial number.

Only what the site's setup names is copied, exactly as it is written. Where a document says two different things, or it isn't
clear which thing it is about, nothing is copied, and the version's problems say so.
"""

from __future__ import annotations

from typing import Any

from .models import CopyRule
from .readers import Found, Names, Read, Said


def mark(read: Read, rules: list[CopyRule], names: Names) -> None:
    """Put on each fact what of it is copied, and of which thing."""
    said: dict[tuple[str, str], list[tuple[Found, Any]]] = {}  # by the thing and the attribute
    for rule in rules:
        for f, thing in _about(read, rule, names):
            told = _told(f)
            for attribute, columns in rule.take.items():
                values = [told[c] for c in columns if told.get(c) not in (None, "")]
                if len(values) == len(columns):
                    said.setdefault((thing, attribute), []).append(
                        (f, values[0] if len(values) == 1 else " ".join(map(str, values)))
                    )
    for (thing, attribute), found in said.items():
        values = list(dict.fromkeys(str(v) for _, v in found))
        if len(values) > 1:
            read.problems.append(f"{attribute} of {thing} is {' and '.join(values)} here, so Lattice gets neither")
            continue
        f, value = found[0]
        f.copies.setdefault(thing, {})[attribute] = value
        if thing not in [n.text for n in f.names]:
            f.names.append(Said(thing))


def _told(f: Found) -> dict[str, Any]:
    """The columns of a row, or the properties of a map's feature."""
    told: dict[str, Any] = f.data.get("properties") or {} if f.kind == "feature" else f.data
    return told


def _about(read: Read, rule: CopyRule, names: Names) -> list[tuple[Found, str]]:
    """The facts that a rule copies from, each with the name of its thing."""
    needs = {*rule.where, *(c for columns in rule.take.values() for c in columns), *([rule.thing] if rule.thing else [])}
    rows = [f for f in read.facts if f.kind in ("row", "table_row", "feature")]
    there = {c for f in rows for c in _told(f)}
    if lost := sorted(needs - there):
        read.problems.append(f"nothing here has {', '.join(lost)}, which the setup copies to Lattice")
        return []
    rows = [f for f in rows if all(str(_told(f).get(c)) == v for c, v in rule.where.items())]
    if rule.thing:
        out = [(f, str(_told(f)[rule.thing]).strip()) for f in rows if _told(f).get(rule.thing) not in (None, "")]
    else:
        title = [f for f in read.facts if rule.title and rule.title.search(f.text)]
        things = list(dict.fromkeys(n.text for f in title for n in names.said(f.text)))
        if len(things) != 1:
            why = f"it names {', '.join(things)}" if things else "nothing here says it"
            read.problems.append(f"which one thing this is about isn't clear, so nothing is copied to Lattice: {why}")
            return []
        out = [(f, things[0]) for f in rows]
    if not rule.pictures and any(f.spot.picture for f, _ in out):
        read.problems.append("what is read from a picture isn't copied to Lattice, unless the setup says `pictures: true`")
        out = [(f, thing) for f, thing in out if not f.spot.picture]
    return out
