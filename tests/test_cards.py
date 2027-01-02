"""The cards about a thing (areed145/relay#841), in the shape of Relay's docs/reference/cards.md."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from dossier.cards import _in_order, _in_words
from dossier.demo import sample_setup
from dossier.models import CardRule, Setup


def cards(api: TestClient, entity: str, *inside: str) -> dict:
    got = api.get("/api/cards", params={"entity": entity, "inside": list(inside)})
    assert got.status_code == 200
    return {c["id"]: c for c in got.json()["cards"]}


def with_cards(svc, made) -> None:
    raw = sample_setup().stored()
    table = next(s for s in raw["sources"] if s["name"] == "cmms")["tables"][0]
    table.pop("cards", None)
    if made is not None:
        table["cards"] = made
    svc.set_up("northfield", Setup.model_validate(raw), "test")


def test_the_sites_setup_says_what_the_rows_of_a_table_are(api):
    got = cards(api, "lt-NCS-B")
    assert [(c["title"], c["rank"]) for c in got.values()][0] == ("Past work orders", "reference")
    assert got["past-work-orders"]["rows"] == [{"text": "High vibration at full load", "note": "2026-10-08, Coupling realigned"}]
    [row] = cards(api, "lt-TWR-S")["open-work-orders"]["rows"]
    assert row == {
        "text": "Battery low at the south tower",
        "note": "2026-11-20, priority 2, New batteries ordered, due in January",
    }


def test_only_what_needs_somebody_is_told_of_what_is_in_it(api):
    got = cards(api, "lt-PAD", "lt-TWR-S", "lt-NCS-B")
    assert list(got) == ["open-work-orders"]
    assert got["open-work-orders"]["rows"][0]["label"] == "TWR-S"


def test_a_drawing_opens_on_the_page_where_the_thing_is(api):
    rows = cards(api, "lt-NCS")["documents"]["rows"]
    drawing = next(r for r in rows if r["label"] == "drawing")
    version, page = drawing["to"]["id"].split("/")
    assert drawing["to"]["kind"] == "page" and drawing["note"] == f"page {page}"
    assert api.get(f"/api/versions/{version}/pages/{page}").status_code == 200


def test_a_table_without_cards_has_one_and_an_empty_list_none(api, svc):
    with_cards(svc, None)
    [row] = cards(api, "lt-NCS-B")["work-orders"]["rows"]
    assert row["text"].startswith("number: 40207; equipment: NCS-B")
    with_cards(svc, [])
    assert "work-orders" not in cards(api, "lt-NCS-B")
    with_cards(svc, [{"title": "Not finished", "rank": "act", "where": {"finished": ""}, "text": "title"}])
    assert "not-finished" not in cards(api, "lt-NCS-B") and cards(api, "lt-TWR-S")["not-finished"]["total"] == 1


def test_a_card_of_a_column_that_is_not_read_is_refused():
    raw = sample_setup().stored()
    table = next(s for s in raw["sources"] if s["name"] == "cmms")["tables"][0]
    table["columns"] = ["number", "equipment", "title"]
    with pytest.raises(ValueError, match="Open work orders.*needs found, priority, raised, status"):
        Setup.model_validate(raw)


def test_a_thing_that_nothing_names_has_no_cards(api):
    assert cards(api, "lt-nobody") == {}


def test_what_is_due_comes_before_what_is_planned():
    days = {d: (datetime.now(UTC).date() + timedelta(d)).isoformat() for d in (-40, -2, 0, 9, 90)}
    rows = [(at, {"text": name}) for name, at in {**{str(d): at for d, at in days.items()}, "never": "", "?": "week 3"}.items()]
    assert [r["text"] for r in _in_order(rows)] == ["?", "0", "-2", "-40", "9", "90", "never"]


def test_the_setup_gives_the_words_around_a_number(api, svc):
    with_cards(svc, [{"title": "Work", "text": "title", "note": ["of priority {priority}", "priority", "for {found}"]}])
    notes = [r["note"] for c in ("lt-TWR-S", "lt-NCS-B") for r in cards(api, c)["work"]["rows"]]
    assert "of priority 2, priority 2, for New batteries ordered, due in January" in notes
    with_cards(svc, [{"title": "Work", "text": "title", "note": ["raised {raised}"], "at": "raised"}])
    assert cards(api, "lt-NCS-B")["work"]["rows"][0]["note"] == "raised 2026-10-08", "the date is there once"
    with_cards(svc, [{"title": "Work", "text": "title", "note": ["raised {raised} for {nobody}"], "at": "raised"}])
    assert cards(api, "lt-NCS-B")["work"]["rows"][0]["note"] == "2026-10-08", "words that are left out take no date along"
    assert _in_words({"due": "2026-12-03T08:00:00"}, "due {due}") == "due 2026-12-03 08:00:00"
    assert CardRule(title="Work", note=["of {priority}", "found"]).columns() == {"priority", "found"}
