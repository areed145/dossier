"""Dossier's configuration: the node, where files and databases are, and the Lattice it asks. What a site has Dossier read is its
setup, sent over the API (:mod:`dossier.setups`)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field, field_validator

from .settings import Model, NodeConfig, Secret, load, parse_duration


class LatticeLink(Model):
    """Ask Lattice which thing a name is. Without it every name waits, and nothing is matched."""

    url: str | None = None
    token: Secret = None
    timeout: float = 10.0
    source: str = Field("dossier", pattern=r"^[a-z0-9][a-z0-9_-]*$", description="The record source Dossier writes as")


class Config(NodeConfig):
    lattice: LatticeLink = Field(default_factory=LatticeLink)
    files: str = Field("dossier-files", description="The folder where Dossier keeps its own copy of every version")
    folders: dict[str, str] = Field(default_factory=dict, description="Folders that a setup may name, each with its path")
    databases: dict[str, Secret] = Field(default_factory=dict, description="Databases that a setup may name, each with its URL")
    every: str = Field("5m", description="How often every source is looked at")
    keep: int = Field(10, ge=1, description="How many versions of each document to keep, the current one included")
    keep_events: str = Field("30d", description="How long an event that was sent stays in the outbox")
    largest: int = Field(50_000_000, ge=1, description="A file with more bytes than this isn't read")
    memory_mb: int = Field(
        3_000, ge=0, description="Reading one file may take this much memory, in a process of its own; 0 reads in Dossier's own"
    )
    seconds: int = Field(3600, ge=1, description="Reading one file may take this long")

    @field_validator("every", "keep_events")
    @classmethod
    def _duration(cls, v: str) -> str:
        parse_duration(v)
        return v


def load_config(path: str | Path | None = None, **overrides: Any) -> Config:
    return load(Config, path, **overrides)
