import pytest

from app import rate_limit
from app.scrapers import source_health


@pytest.fixture(autouse=True)
def _fresh_limits_and_cooldowns():
    """Each test starts with empty rate-limit counters and no source cooldowns."""
    rate_limit._memory_counters.clear()
    source_health.reset()
    yield
    rate_limit._memory_counters.clear()
    source_health.reset()
