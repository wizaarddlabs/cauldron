import pytest

from app import blocklist, config_store, rate_limit
from app.scrapers import source_health


@pytest.fixture(autouse=True)
def _fresh_limits_and_cooldowns():
    """Each test starts with empty rate-limit counters and no source cooldowns."""
    rate_limit._memory_counters.clear()
    source_health.reset()
    yield
    rate_limit._memory_counters.clear()
    source_health.reset()


@pytest.fixture(autouse=True)
def _private_database(monkeypatch, tmp_path):
    """Each test gets its own SQLite file, so nothing touches /data."""
    monkeypatch.setattr(config_store, "DB", tmp_path / "cauldron.db")
    blocklist.reset()
    yield
    blocklist.reset()
