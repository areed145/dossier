"""Which of the things that a document says Lattice gets a copy of, such as a pump's maker and serial number, and which are
limits that Sigint compares with its own.

Only what the site's setup names is copied, exactly as it is written. Where a document says two different things, or it isn't
clear which thing it is about, nothing is taken, and the version's problems say so.
"""

from __future__ import annotations

import math
import re
from typing import Any

from .models import AboutRule, CopyRule, LimitRule
from .readers import Found, Names, Read, Said


def mark(read: Read, rules: list[CopyRule], names: Names) -> None:
    """Put on each fact what of it is copied, and of which thing."""
    said: dict[tuple[str, str], list[tuple[Found, Any]]] = {}  # by the thing and the attribute
    for rule in rules:
        rows = _about(read, rule, names, {c for columns in rule.take.values() for c in columns})
        if not rule.pictures and any(f.spot.picture for f, _ in rows):
            read.problems.append("what is read from a picture isn't copied to Lattice, unless the setup says `pictures: true`")
            rows = [(f, thing) for f, thing in rows if not f.spot.picture]
        for f, thing in rows:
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


def limits(read: Read, rules: list[LimitRule], names: Names) -> None:
    """Put on each fact the limits in it, and of which reading of which thing."""
    said: dict[tuple[str, ...], list[tuple[Found, dict[str, Any]]]] = {}
    for rule in rules:
        ways = [("low", c) for c in rule.low] + [("high", c) for c in rule.high]
        columns = {c for _, c in ways} | {c for c in (rule.reading_in, rule.unit) if c}
        for f, thing in _about(read, rule, names, columns):
            told = _told(f)
            if rule.thing and len(inside := names.said(thing)) == 1:  # "Level of SWD, high"
                thing = inside[0].text
            reading = rule.reading or str(told.get(rule.reading_in or "") or "").strip()
            unit = str(told.get(rule.unit or "") or "").strip() or None
            for way, column in ways:
                if (raw := told.get(column)) in (None, "") or not reading:
                    continue
                if (value := _number(raw)) is None:
                    read.problems.append(
                        f"{column} of {thing}, {reading}, is {raw}, which isn't a number: no limit is taken from it"
                    )
                    continue
                limit = {"thing": thing, "reading": reading, "way": way, "value": value, "unit": unit, "called": column}
                said.setdefault((thing, reading, way, column), []).append((f, limit))
    for (thing, reading, _, column), found in said.items():
        if len(values := dict.fromkeys(f"{x['value']:.15g} {x['unit'] or ''}".strip() for _, x in found)) > 1:
            read.problems.append(f"{column} of {thing}, {reading}, is {' and '.join(values)} here, so neither is a limit")
            continue
        f, limit = found[0]
        f.limits.append(limit)
        if thing not in [n.text for n in f.names]:
            f.names.append(Said(thing))


def _number(raw: Any) -> float | None:
    """A number as it is written, with commas between thousands or none. Nothing is guessed: 1,5 is no number here."""
    text = str(raw).strip()
    if isinstance(raw, int | float) and not isinstance(raw, bool):
        value = float(raw)
    elif re.fullmatch(r"[-+]?(\d+|\d{1,3}(,\d{3})+)(\.\d+)?", text):
        value = float(text.replace(",", ""))
    else:
        return None
    return value if math.isfinite(value) else None


def _told(f: Found) -> dict[str, Any]:
    """The columns of a row, or the properties of a map's feature."""
    told: dict[str, Any] = f.data.get("properties") or {} if f.kind == "feature" else f.data
    return told


def _about(read: Read, rule: AboutRule, names: Names, columns: set[str]) -> list[tuple[Found, str]]:
    """The facts that a rule takes ``columns`` from, each with the name of its thing."""
    needs = {*rule.where, *columns, *([rule.thing] if rule.thing else [])}
    rows = [f for f in read.facts if f.kind in ("row", "table_row", "feature")]
    there = {c for f in rows for c in _told(f)}
    if not needs & there:  # one of many files that a rule is for, without such a table
        return []
    if lost := sorted(needs - there):
        read.problems.append(f"nothing here has {', '.join(lost)}, which the setup asks for")
        return []
    rows = [f for f in rows if all(p.fullmatch(str(_told(f).get(c))) for c, p in rule.where.items())]
    if rule.thing:
        out = [(f, str(_told(f)[rule.thing]).strip()) for f in rows if _told(f).get(rule.thing) not in (None, "")]
    else:
        title = [f for f in read.facts if rule.title and rule.title.search(f.text)]
        things = list(dict.fromkeys(n.text for f in title for n in names.said(f.text)))
        if len(things) != 1:
            why = f"it names {', '.join(things)}" if things else "nothing here says it"
            read.problems.append(f"which one thing this is about isn't clear, so nothing is taken from its rows: {why}")
            return []
        out = [(f, things[0]) for f in rows]
    return out
