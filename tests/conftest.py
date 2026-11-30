import pytest

from app import rate_limit


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """Each test starts with empty in-memory rate-limit counters."""
    rate_limit._memory_counters.clear()
    yield
    rate_limit._memory_counters.clear()
