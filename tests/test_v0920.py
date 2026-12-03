"""v0.9.20: the early reply waits for results the caller will actually keep."""

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api import stremio
from app.main import app
from app.models import TorrentResult
from app.scrapers import aggregator
from tests.test_fast_search import FakeScraper, setup  # noqa: F401
from tests.test_season_packs import CONFIG_ID, _series_media


def _r(title, h):
    return TorrentResult(title=title, info_hash=h * 40, magnet="magnet:?", source="x", seeders=1)


PACK = _r("Show S01 1080p WEB", "a")
EPISODE = _r("Show S01E06 1080p WEB", "b")


async def _series(**kwargs):
    return await aggregator.search_all(
        "Show", imdb_id="tt9", media_type="series", season="1", episode="6", fast=True, **kwargs
    )


def _episode_only(result):
    return "S01E06" in result.title


async def test_waits_past_results_the_caller_would_drop(setup):  # noqa: F811
    setup(FakeScraper("comet", [PACK]), FakeScraper("prowlarr", [EPISODE], delay=0.3))

    results = await _series(usable=_episode_only)

    assert EPISODE.info_hash in {r.info_hash for r in results}


async def test_without_check_replies_with_first_usable_results(setup):  # noqa: F811
    setup(FakeScraper("comet", [PACK]), FakeScraper("prowlarr", [EPISODE], delay=0.3))

    results = await _series()

    assert [r.info_hash for r in results] == [PACK.info_hash]
    await asyncio.gather(*list(aggregator._background))



@pytest.mark.parametrize("allow", [True, False])
def test_stream_endpoint_passes_its_episode_filter(monkeypatch, allow):
    seen = {}

    async def search_all(*args, usable=None, **kwargs):
        seen["usable"] = usable
        return []

    monkeypatch.setattr(
        stremio,
        "load_config",
        lambda _: {"provider": "realdebrid", "api_key": "k", "allow_season_packs": allow},
    )
    monkeypatch.setattr(stremio, "resolve_media", _series_media())
    monkeypatch.setattr(stremio, "search_all", search_all)

    TestClient(app).get(f"/{CONFIG_ID}/stream/series/tt1:3:5.json")

    check = seen["usable"]
    assert check(_r("The.Bear.S03E05.1080p", "e"))
    assert not check(_r("The.Bear.S03E06.1080p", "f"))
    assert check(_r("The.Bear.S03.1080p", "d")) is allow
