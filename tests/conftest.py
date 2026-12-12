"""Shared test fixtures and a strict settings factory.

Tests always run against a throwaway data directory; nothing touches `data/`.
"""

from __future__ import annotations

import pathlib
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass

import pytest

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from ocrp import config  # noqa: E402
from ocrp.domains.retail.generator import Seeds  # noqa: E402
from ocrp.domains.retail.store import seed_all  # noqa: E402

ANCHOR = {
    "customer": "CUST-10042",
    "account": "ACC-10042",
    "order": "ORD-88421",
    "line": "OL-88421-01",
    "unit": "UNIT-88421-01-1",
    "entitlement": "ENT-88421-01-1",
    "sku": "LED-JKT-HARBOR-NVY-M",
    "paid_minor": 8995,
    "policy": "RET-90D-v1",
}


@dataclass
class Store:
    settings: config.Settings
    seeds: Seeds
    tmpdir: pathlib.Path

    def db(self, name: str = "ocrp"):
        from ocrp.persistence import db as dbmod

        return dbmod.connect(self.settings.db_path(name))


@pytest.fixture()
def store() -> Iterator[Store]:
    with tempfile.TemporaryDirectory() as td:
        settings = config.Settings(
            data_dir=pathlib.Path(td), profile="smoke", seed=117,
            as_of="2026-12-11T12:00:00Z",
        )
        seeds = Seeds("smoke", 117, "2026-12-11T12:00:00Z")
        seed_all(settings, seeds, reset=True)
        yield Store(settings, seeds, pathlib.Path(td))


@pytest.fixture()
def empty_store() -> Iterator[Store]:
    """Migrated but unseeded databases, for migration/CLI tests."""
    with tempfile.TemporaryDirectory() as td:
        settings = config.Settings(
            data_dir=pathlib.Path(td), profile="smoke", seed=117,
            as_of="2026-12-11T12:00:00Z",
        )
        from ocrp.persistence import migrator

        migrator.migrate_all(settings.data_dir, settings.all_db_paths)
        yield Store(settings, Seeds("smoke", 117, "2026-12-11T12:00:00Z"), pathlib.Path(td))
