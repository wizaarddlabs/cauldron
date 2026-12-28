"""v1.2.10: EZTV is searched by IMDb number and keeps only that show."""

import httpx
import pytest

from app import http_client
from app.scrapers.public.eztv import _imdb_number
from app.scrapers.public_scraper import PublicScraper

SHOW = "a" * 40
OTHER = "b" * 40
requests: list[httpx.Request] = []


def _torrent(title, info_hash, imdb_id):
    return {
        "title": title,
        "magnet_url": f"magnet:?xt=urn:btih:{info_hash}&dn=x",
        "hash": info_hash,
        "size_bytes": "1000",
        "seeds": 5,
        "peers": 1,
        "imdb_id": imdb_id,
    }


def _handler(request: httpx.Request) -> httpx.Response:
    requests.append(request)
    return httpx.Response(
        200,
        json={
            "torrents": [
                _torrent("Om El Donya S01E09 1080p WEB", SHOW, "26422326"),
                # What EZTV returns for an ID it doesn't know: newest uploads.
                _torrent("Some Other Show S01E09 FRENCH 1080p", OTHER, "1234567"),
                _torrent("No ID S01E09", "c" * 40, ""),
            ]
        },
    )


@pytest.fixture
def mocked_http(monkeypatch):
    requests.clear()
    client = httpx.AsyncClient(transport=httpx.MockTransport(_handler))
    monkeypatch.setattr(http_client, "_client", client)
    yield
    monkeypatch.setattr(http_client, "_client", None)


@pytest.mark.parametrize(
    "value, expected",
    [
        ("tt26422326", "26422326"),
        ("tt0452046", "452046"),
        ("0452046", "452046"),
        ("452046", "452046"),
        ("", None),
        (None, None),
        ("kitsu:1", None),
    ],
)
def test_imdb_number(value, expected):
    assert _imdb_number(value) == expected


async def test_sends_number_and_keeps_only_requested_show(mocked_http):
    results = await PublicScraper()._search_eztv(["Om El Donya"], "tt26422326")

    assert [r.info_hash for r in results] == [SHOW]
    assert results[0].size_bytes == 1000
    assert requests[0].url.params["imdb_id"] == "26422326"


async def test_leading_zeros_match(mocked_http):
    # EZTV reports IDs as numbers; IMDb IDs can start with zeros.
    results = await PublicScraper()._search_eztv([], "tt026422326")

    assert [r.info_hash for r in results] == [SHOW]


async def test_no_imdb_id_means_no_request(mocked_http):
    assert await PublicScraper()._search_eztv(["Om El Donya"], None) == []
    assert requests == []
