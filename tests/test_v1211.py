"""v1.2.11: EZTV pages back to older episodes of long-running shows."""

import httpx
import pytest

from app import http_client
from app.scrapers.public import eztv
from app.scrapers.public_scraper import PublicScraper

IMDB = "2100976"
pages_requested: list[int] = []


def _torrent(n, season, episode):
    info_hash = f"{n:040x}"
    return {
        "title": f"Impractical Jokers S{season:02d}E{episode:02d} 720p HDTV",
        "magnet_url": f"magnet:?xt=urn:btih:{info_hash}",
        "seeds": 3,
        "peers": 0,
        "imdb_id": IMDB,
        "season": str(season),
        "episode": str(episode),
    }


# Newest first, 10 a page (the page size is patched below): seasons 5 to 1,
# 10 episodes each, so S2E05 is on page 4.
CATALOGUE = [
    _torrent(n, season, episode)
    for n, (season, episode) in enumerate(
        (s, e) for s in range(5, 0, -1) for e in range(10, 0, -1)
    )
]


def _handler(request: httpx.Request) -> httpx.Response:
    page = int(request.url.params.get("page", 1))
    size = int(request.url.params["limit"])
    pages_requested.append(page)
    return httpx.Response(
        200,
        json={
            "torrents_count": len(CATALOGUE),
            "torrents": CATALOGUE[(page - 1) * size : page * size],
        },
    )


@pytest.fixture
def mocked_http(monkeypatch):
    pages_requested.clear()
    monkeypatch.setattr(eztv, "_PAGE_SIZE", 10)
    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    monkeypatch.setattr(http_client, "_client", client)
    yield
    monkeypatch.setattr(http_client, "_client", None)


def _episodes(results):
    return {r.title.split()[2] for r in results}


async def test_pages_until_past_requested_episode(mocked_http):
    results = await PublicScraper()._search_eztv([], f"tt{IMDB}", "2", "5")

    assert "S02E05" in _episodes(results)
    # Page 4 holds S02E10..S02E01, older than S02E05: no need for page 5.
    assert pages_requested == [1, 2, 3, 4]


async def test_newest_episode_needs_one_page(mocked_http):
    results = await PublicScraper()._search_eztv([], f"tt{IMDB}", "5", "9")

    assert "S05E09" in _episodes(results)
    assert pages_requested == [1]


async def test_stops_at_page_cap(mocked_http, monkeypatch):
    monkeypatch.setattr(eztv, "_MAX_PAGES", 2)

    results = await PublicScraper()._search_eztv([], f"tt{IMDB}", "1", "1")

    assert "S01E01" not in _episodes(results)
    assert pages_requested == [1, 2]


async def test_stops_when_show_runs_out(mocked_http):
    # Older than anything EZTV has: S01E01 is the last release, on page 5.
    await PublicScraper()._search_eztv([], f"tt{IMDB}", "1", "1")

    assert pages_requested == [1, 2, 3, 4, 5]


async def test_without_episode_fetches_one_page(mocked_http):
    await PublicScraper()._search_eztv([], f"tt{IMDB}")

    assert pages_requested == [1]


def test_site_searches_pass_season_and_episode(monkeypatch):
    seen = {}

    def fake(queries, imdb_id=None, season=None, episode=None):
        seen.update(imdb_id=imdb_id, season=season, episode=episode)
        return None

    scraper = PublicScraper()
    monkeypatch.setattr(scraper, "_search_eztv", fake)
    # Only EZTV is wanted here: don't start (and leave unawaited) the rest.
    monkeypatch.setattr(
        scraper, "_limited", lambda name, search: search and search.close()
    )
    scraper.site_searches(
        "Impractical Jokers",
        imdb_id="tt2100976",
        season="2",
        episode="24",
        media_type="series",
    )

    assert seen == {"imdb_id": "tt2100976", "season": "2", "episode": "24"}
