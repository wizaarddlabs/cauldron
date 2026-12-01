"""v0.9.12: searches that found nothing are cached briefly."""

from app.models import TorrentResult
from app.scrapers import aggregator


async def _ttl_for(monkeypatch, results):
    calls = []

    async def fake_cache_set(key, value, ttl_seconds):
        calls.append(ttl_seconds)

    monkeypatch.setattr(aggregator, "cache_set", fake_cache_set)
    monkeypatch.setattr(aggregator.settings, "cache_ttl_stream_search", 1800)
    monkeypatch.setattr(aggregator.settings, "cache_ttl_stream_search_empty", 300)

    await aggregator._store_results("streams:v1:series:tt1:8:5", results)
    return calls


async def test_results_are_cached_for_the_full_time(monkeypatch):
    result = TorrentResult(title="Show S08E05 1080p", info_hash="a" * 40, magnet="magnet:?", source="x")
    assert await _ttl_for(monkeypatch, [result]) == [1800]


async def test_empty_results_are_cached_briefly(monkeypatch):
    assert await _ttl_for(monkeypatch, []) == [300]
