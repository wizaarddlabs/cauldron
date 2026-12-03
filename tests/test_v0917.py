"""v0.9.17: TPB spacing and escalating cooldowns; Season 0 (specials) searches."""

from app.scrapers import source_health
from app.scrapers.prowlarr import ProwlarrScraper
from app.scrapers.public_scraper import PublicScraper


def _clock(monkeypatch, start=1000.0):
    clock = [start]
    monkeypatch.setattr(source_health.time, "monotonic", lambda: clock[0])
    return clock


def test_tpb_requests_are_spaced_across_searches(monkeypatch):
    clock = _clock(monkeypatch)

    assert source_health.reserve("tpb")
    assert not source_health.reserve("tpb")          # another search, same moment
    clock[0] += source_health.MIN_INTERVAL["tpb"]
    assert source_health.reserve("tpb")
    # Sources without a spacing rule are never held back.
    assert source_health.reserve("nyaa") and source_health.reserve("nyaa")


def test_repeated_429s_double_the_pause_until_a_success(monkeypatch):
    clock = _clock(monkeypatch)
    base = source_health.COOLDOWN_RATE_LIMITED

    source_health.record_response("tpb", 429)
    assert source_health.seconds_left("tpb") == base

    # Refused again right after coming back: twice as long.
    clock[0] += base
    source_health.record_response("tpb", 429)
    assert source_health.seconds_left("tpb") == 2 * base

    # More 429s while still paused don't escalate further.
    source_health.record_response("tpb", 429)
    assert source_health.seconds_left("tpb") == 2 * base

    clock[0] += 2 * base
    source_health.record_response("tpb", 429)
    assert source_health.seconds_left("tpb") == 4 * base

    # Capped at an hour.
    for _ in range(10):
        clock[0] += source_health.MAX_COOLDOWN
        source_health.record_response("tpb", 429)
    assert source_health.seconds_left("tpb") == source_health.MAX_COOLDOWN

    # A normal answer resets it.
    clock[0] += source_health.MAX_COOLDOWN
    source_health.record_response("tpb", 200)
    source_health.record_response("tpb", 429)
    assert source_health.seconds_left("tpb") == base


def test_season_zero_searches_name_the_special():
    assert ProwlarrScraper._queries(None, "Show", 0, 1, "series") == [
        "Show S00E01",
        "Show S00",
    ]
    assert "Show S00E01" in PublicScraper._build_queries(None, "Show", 0, 1, "series")
