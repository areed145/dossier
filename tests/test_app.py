"""The HTTP API, the MCP server and the command line over the sample's site."""

from __future__ import annotations

import json
import sys

import pytest
from fastapi.testclient import TestClient

from dossier.app import create_app
from dossier.cli import main
from dossier.mcp_server import build_server


def test_a_drawing_is_shown_with_its_facts(api):
    [d] = api.get("/api/documents", params={"type": "drawing"}).json()["items"]
    doc = api.get(f"/api/documents/{d['id']}").json()
    v = doc["versions"][0]
    page = api.get(f"/api/versions/{v['id']}/pages/1")
    assert page.headers["content-type"] == "image/png" and page.content.startswith(b"\x89PNG")
    assert api.get(f"/api/versions/{v['id']}/pages/2").status_code == 404
    file = api.get(f"/api/versions/{v['id']}/file")
    assert file.content.startswith(b"%PDF") and "attachment" in file.headers["content-disposition"]
    assert api.get(f"/api/documents/{d['id']}/changes").json()["added"] == []


def test_facts_are_found_by_words_and_by_thing(api):
    got = api.get("/api/facts", params={"q": "seal pump"}).json()
    assert got["total"] >= 1 and all("seal" in f["text"].lower() for f in got["items"] if "seal" not in f["cite"].lower())
    f = got["items"][0]
    assert api.get(f"/api/facts/{f['id']}").json() == f
    assert api.get("/api/facts", params={"q": "100%"}).json()["total"] == 0
    assert api.get("/api/facts", params={"project": "nobody"}).json()["total"] == 0
    assert api.get("/api/facts/none").status_code == 404


def test_a_person_settles_a_name_and_a_line(api):
    names = api.get("/api/names", params={"state": "waiting"}).json()
    n = next(x for x in names["items"] if x["text"] == "SWD PUMP")
    path = f"/api/names/{n['id']}/decide"
    assert api.post(path, json={"entity": n["could_be"][0]["id"], "by": "agent:seer"}).status_code == 403
    assert api.post(path, json={"entity": "lt-none", "by": "Sam"}).status_code == 422
    assert api.post(path, json={"entity": n["could_be"][0]["id"], "by": "Sam"}).json()["state"] == "matched"
    [c] = api.get("/api/connections", params={"state": "waiting"}).json()["items"]
    assert api.post(f"/api/connections/{c['id']}/decide", json={"accept": True, "by": "Sam"}).json()["state"] == "accepted"
    v = api.get("/api/documents").json()["items"][0]["current"]
    assert api.post(f"/api/versions/{v}/decide", json={"let_through": True, "by": "Sam"}).status_code == 409
    assert api.get("/api/projects").json()[0]["open"] == 1


def test_lattice_away_is_said(api, lattice):
    lattice.away = True
    n = api.get("/api/names", params={"state": "waiting"}).json()["items"][0]
    assert api.post(f"/api/names/{n['id']}/decide", json={"entity": "lt-SWD-P", "by": "Sam"}).status_code == 502
    api.post("/api/look")
    ready = api.get("/readyz")
    assert ready.status_code == 503 and ready.json()["checks"] == {"relay": True, "lattice": False, "sources": True}
    assert api.get("/healthz").json()["away"] == 1 and "refused" in api.get("/api/info").json()["away"]["lattice"]


def test_setups_come_and_go(api):
    setup = api.get("/api/setups/northfield").json()["setup"]
    assert api.put("/api/setups/northfield", json=setup).json()["changed"] is False
    assert len(api.get("/api/setups").json()) == 1
    assert api.put("/api/setups/x", params={"dry_run": True}, json=setup).json()["changed"] is True
    assert api.get("/api/setups/x").status_code == 404
    assert api.put("/api/setups/x", json=setup | {"names": {"patterns": ["("], "scheme": "s"}}).status_code == 422
    assert api.delete("/api/setups/northfield").status_code == 200
    assert api.delete("/api/setups/northfield").status_code == 404


def test_a_token_guards_everything_but_the_page(svc):
    svc.cfg.http.token = "secret"
    with TestClient(create_app(svc.cfg, svc, start=False)) as c:
        open_ = {"/", "/web", "/healthz", "/readyz", "/static/logo.svg"}
        assert all(c.get(p).status_code == 200 for p in open_)
        for route, how in c.get("/openapi.json").json()["paths"].items():
            for method in how:
                assert c.request(method, route).status_code == 401, route
        assert c.get("/api/info", headers={"Authorization": "Bearer secret"}).json()["sites"] == ["northfield"]
        assert c.get("/static/none.js").status_code == 404


async def test_agents_read_and_decide_nothing(svc):
    from fastmcp import Client

    await svc.look()
    async with Client(build_server(svc)) as c:
        tools = await c.list_tools()
        assert all(t.annotations and t.annotations.read_only_hint for t in tools)
        found = (await c.call_tool("search_documents", {"entity": "lt-W-104"})).structured_content
        assert found["total"] >= 3 and all(f["cite"] for f in found["facts"])
        for tool in ("list_projects", "list_documents", "list_connections"):
            assert (await c.call_tool(tool, {})).structured_content["result"]


@pytest.fixture
def node(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs/a.md").write_text("# Start\nOpen W-101.\n")
    cfg = tmp_path / "dossier.yaml"
    cfg.write_text(
        json.dumps({"store": f"sqlite:///{tmp_path}/d.db", "files": f"{tmp_path}/f", "folders": {"docs": f"{tmp_path}/docs"}})
    )
    setup = tmp_path / "setup.yaml"
    rule = {"match": "*.md", "type": "procedure", "reader": {"type": "text"}}
    source = {"name": "docs", "type": "folder", "at": "docs", "documents": [rule]}
    names = {"patterns": ["W-\\d+"], "scheme": "element"}
    setup.write_text(json.dumps({"namespace": "n", "names": names, "sources": [source]}))
    return cfg, setup


def test_the_command_line_checks_looks_and_searches(node, capsys):
    from dossier.app import build_service
    from dossier.config import load_config
    from dossier.models import Setup

    cfg, setup = map(str, node)
    main(["--config", cfg, "check", "--setup", setup])
    assert "every name waits" in capsys.readouterr().out
    build_service(load_config(cfg)).set_up("n", Setup.model_validate_json(node[1].read_text()), "test")
    main(["--config", cfg, "look"])
    assert capsys.readouterr().out.startswith("1 read\nlattice: ")
    main(["--config", cfg, "search", "open"])
    assert "a, version 1, “Start”, line 1" in capsys.readouterr().out
    main(["--config", cfg, "search", "open", "--json"])
    assert json.loads(capsys.readouterr().out)[0]["text"] == "Open W-101."
    main([])
    node[1].write_text(node[1].read_text().replace('"at": "docs"', '"at": "none"'))
    with pytest.raises(SystemExit, match="isn't one of this node's"):
        main(["--config", cfg, "check", "--setup", setup])


def test_the_demo_and_the_service_start(monkeypatch, node):
    import uvicorn

    ran = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: ran.append(app.title))
    main(["demo"])
    main(["--config", str(node[0]), "serve"])
    assert ran == ["Dossier", "Dossier"] and "dossier.demo" in sys.modules
