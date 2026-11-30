"""Stremio fast search: early reply, background completion, result cache."""

import asyncio

import pytest

from app.cache import store
from app.models import TorrentResult
from app.scrapers import aggregator


class FakeScraper:
    def __init__(self, name, results, delay=0.0):
        self.name = name
        self.results = results
        self.delay = delay
        self.calls = 0

    async def search(self, query, **kwargs):
        self.calls += 1
        await asyncio.sleep(self.delay)
        return list(self.results)


def _result(title, h, source="tpb"):
    return TorrentResult(title=title, info_hash=h, magnet="magnet:?", source=source, seeders=1)


FAST = _result("Movie 2024 1080p", "a" * 40)
SLOW = _result("Movie 2024 2160p", "b" * 40)
JUNK = _result("Unrelated Anime 01", "c" * 40)


@pytest.fixture
def setup(monkeypatch):
    monkeypatch.setattr(store.settings, "redis_url", None)
    monkeypatch.setattr(store.settings, "disable_cache", False)
    monkeypatch.setattr(store, "_redis_client", None)
    store._memory_store.clear()
    monkeypatch.setattr(aggregator.settings, "search_soft_timeout_seconds", 0.1)

    def use(*scrapers):
        monkeypatch.setattr(aggregator, "_SCRAPERS", list(scrapers))

    yield use
    store._memory_store.clear()


async def _search(**kwargs):
    return await aggregator.search_all("Movie", imdb_id="tt1", media_type="movie", year=2024, **kwargs)


async def test_replies_with_fast_sources_then_caches_everything(setup):
    fast, slow = FakeScraper("comet", [FAST]), FakeScraper("prowlarr", [SLOW], delay=0.4)
    setup(fast, slow)

    loop = asyncio.get_running_loop()
    started = loop.time()
    first = await _search(fast=True)

    assert [r.info_hash for r in first] == [FAST.info_hash]
    assert loop.time() - started < 0.35

    # The slow source finishes in the background and fills the cache.
    await asyncio.gather(*aggregator._background)
    second = await _search(fast=True)

    assert {r.info_hash for r in second} == {FAST.info_hash, SLOW.info_hash}
    assert fast.calls == slow.calls == 1  # served from the cache


async def test_keeps_waiting_while_only_unusable_results_are_in(setup):
    # Past the soft deadline, but only junk that fails the title filter has
    # arrived: wait for the source with real results.
    setup(FakeScraper("nyaa", [JUNK]), FakeScraper("comet", [SLOW], delay=0.3))

    results = await _search(fast=True)

    assert [r.info_hash for r in results] == [SLOW.info_hash]


async def test_without_fast_every_source_is_awaited_and_nothing_cached(setup):
    setup(FakeScraper("comet", [FAST]), FakeScraper("prowlarr", [SLOW], delay=0.3))

    results = await _search()

    assert {r.info_hash for r in results} == {FAST.info_hash, SLOW.info_hash}
    assert not store._memory_store


async def test_account_results_are_never_cached(setup, monkeypatch):
    setup(FakeScraper("comet", [FAST]))
    mine = _result("Movie 2024 720p", "d" * 40, source="torrin-account")

    async def account_search(api_key):
        return [mine]

    monkeypatch.setattr(aggregator, "_safe_torrin_account_search", account_search)

    with_account = await _search(fast=True, account_provider="torrin", account_api_key="k")
    assert {r.info_hash for r in with_account} == {FAST.info_hash, mine.info_hash}

    # Someone else, same title: shared cache only.
    other = await _search(fast=True)
    assert [r.info_hash for r in other] == [FAST.info_hash]


async def test_cache_is_per_episode(setup):
    show = FakeScraper("comet", [_result("Show S01E01 1080p", "e" * 40)])
    setup(show)

    await aggregator.search_all("Show", imdb_id="tt2", media_type="series", season="1", episode="1", fast=True)
    await aggregator.search_all("Show", imdb_id="tt2", media_type="series", season="1", episode="2", fast=True)

    assert show.calls == 2
