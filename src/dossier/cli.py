"""``dossier``: run the service or its MCP server, look at the sources once, search what they say, check a config, or demo."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .config import Config, load_config


def _serve(cfg: Config, a: argparse.Namespace) -> None:
    import uvicorn

    from .app import create_app

    cfg.http.host, cfg.http.port = a.host or cfg.http.host, a.port or cfg.http.port
    if not cfg.http.token and cfg.http.host not in ("127.0.0.1", "::1", "localhost"):
        print("dossier: http.token isn't set, so only this computer can reach it", file=sys.stderr)
        cfg.http.host = "127.0.0.1"
    uvicorn.run(create_app(cfg), host=cfg.http.host, port=cfg.http.port, log_level="info")


def _mcp(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service
    from .mcp_server import build_server

    mcp = build_server(build_service(cfg))
    if a.transport == "http":
        mcp.run(transport="http", host=a.host or "127.0.0.1", port=a.port or cfg.http.port + 1)
    else:
        mcp.run()


def _look(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service

    async def once() -> dict[str, Any]:
        svc = build_service(cfg)
        try:
            return await svc.look(a.site)
        finally:
            await svc.lattice.close()

    got = asyncio.run(once())
    print(json.dumps(got) if a.json else f"{got['read']} read" + "".join(f"\n{k}: {why}" for k, why in got["away"].items()))


def _search(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service

    rows, total = build_service(cfg).facts(q=" ".join(a.words), limit=a.limit)
    if a.json:
        print(json.dumps([f.model_dump(mode="json") for f in rows]))
        return
    for f in rows:
        print(f"{f.cite}\n    {' '.join(f.text.split())[:300]}")
    print(f"{len(rows)} of {total}")


def _check(cfg: Config, a: argparse.Namespace) -> None:
    from .app import build_service

    cfg.store = "memory"
    if a.setup:
        import yaml

        from .models import Setup

        plan = build_service(cfg).set_up(
            "check", Setup.model_validate(yaml.safe_load(a.setup.read_text())), "check", dry_run=True
        )
        for w in plan.warnings:
            print(f"warning: {w}")
    print("ok")


def _recognize(cfg: Config, a: argparse.Namespace) -> None:
    from .behind import searchable

    a.to.write_bytes(searchable(a.file.read_bytes()))
    print(f"{a.to}: look at what was recognized before you rely on it")


def _demo(cfg: Config, a: argparse.Namespace) -> None:
    from .demo import run

    run(a.port or cfg.http.port)


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="dossier", description="What other systems and documents say, and where they say it.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--config", help="the node's YAML file (DOSSIER_CONFIG)")
    sub = p.add_subparsers(dest="command")
    s = sub.add_parser("serve", help="the HTTP API and the web page, looking at the sources as it runs")
    m = sub.add_parser("mcp", help="serve agents over MCP")
    m.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    d = sub.add_parser("demo", help="run alone, with a made-up drawing, procedure and table")
    for x in (s, m, d):
        x.add_argument("--host")
        x.add_argument("--port", type=int)
    k = sub.add_parser("look", help="look at the sources once, now")
    k.add_argument("--site")
    f = sub.add_parser("search", help="what documents say with these words in it")
    f.add_argument("words", nargs="+")
    f.add_argument("--limit", type=int, default=20)
    for x in (k, f):
        x.add_argument("--json", action="store_true")
    c = sub.add_parser("check", help="check a config file, and a site's setup, without starting anything")
    c.add_argument("--setup", type=Path)
    r = sub.add_parser(
        "recognize", help="put the text on a scan behind its picture, for a Dossier without the extra scan to read"
    )
    r.add_argument("file", type=Path, help="a picture, or a PDF whose pages are pictures")
    r.add_argument("to", type=Path, help="the PDF to write")
    a = p.parse_args(argv)
    if not a.command:
        p.print_help()
        return
    try:
        run = {"serve": _serve, "mcp": _mcp, "look": _look, "search": _search, "check": _check, "demo": _demo}
        run["recognize"] = _recognize
        run[a.command](load_config(a.config), a)
    except ValueError as e:
        sys.exit(f"dossier: {e}")
