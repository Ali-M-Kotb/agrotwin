"""Tests never call live land-cover services: the farmland check answers from its cache only."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))


@pytest.fixture(autouse=True)
def _land_cache_only(monkeypatch):
    import landcheck
    real = landcheck.check
    monkeypatch.setattr(landcheck, "check", lambda lat, lon, ndvi_cached=None, offline=False: real(lat, lon, ndvi_cached, offline=True))
    yield
