from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dossier.app import create_app
from dossier.demo import FakeLattice, sample_service, sample_setup
from dossier.service import DossierService


@pytest.fixture
def lattice() -> FakeLattice:
    return FakeLattice()


@pytest.fixture
def svc(tmp_path: Path, lattice: FakeLattice) -> DossierService:
    """The sample's site set up, and not looked at yet."""
    s = sample_service(tmp_path, lattice=lattice, memory_mb=0)  # read in this process: `test_apart` has the other
    s.set_up("northfield", sample_setup(), "test")
    return s


@pytest.fixture
def api(svc: DossierService) -> Iterator[TestClient]:
    with TestClient(create_app(svc.cfg, svc, start=False)) as c:
        c.post("/api/look")
        yield c
