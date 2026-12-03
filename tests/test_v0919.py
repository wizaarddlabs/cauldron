"""v0.9.19: identical searches running at the same time share one set of source queries."""

import asyncio

from app.scrapers import aggregator
from tests.test_fast_search import FAST, SLOW, FakeScraper, _search, setup  # noqa: F401


async def test_concurrent_identical_searches_query_sources_once(setup):  # noqa: F811
    fast, slow = FakeScraper("comet", [FAST]), FakeScraper("prowlarr", [SLOW], delay=0.3)
    setup(fast, slow)

    first, second = await asyncio.gather(_search(fast=True), _search(fast=True))

    assert [r.info_hash for r in first] == [r.info_hash for r in second] == [FAST.info_hash]
    assert fast.calls == slow.calls == 1

    await asyncio.gather(*list(aggregator._background))
    assert aggregator._inflight == {}

    cached = await _search(fast=True)
    assert {r.info_hash for r in cached} == {FAST.info_hash, SLOW.info_hash}
    assert fast.calls == slow.calls == 1


async def test_different_searches_are_not_shared(setup):  # noqa: F811
    comet = FakeScraper("comet", [FAST])
    setup(comet)

    await asyncio.gather(
        aggregator.search_all("Movie", imdb_id="tt1", media_type="movie"),
        aggregator.search_all("Movie", imdb_id="tt2", media_type="movie"),
    )

    assert comet.calls == 2


async def test_finished_search_runs_again(setup):  # noqa: F811
    comet = FakeScraper("comet", [FAST])
    setup(comet)

    await aggregator.search_all("Movie", imdb_id="tt1", media_type="movie")
    await asyncio.gather(*list(aggregator._background))
    await aggregator.search_all("Movie", imdb_id="tt1", media_type="movie")

    assert comet.calls == 2
