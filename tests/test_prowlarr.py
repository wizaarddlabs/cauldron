import base64

import httpx
import pytest

from app import http_client
from app.scrapers import prowlarr as prowlarr_module
from app.scrapers.prowlarr import ProwlarrScraper, hash_from_magnet

HEX = "a" * 40
HEX_B = "b" * 40
HEX_C = "c" * 40
HEX_D = "d" * 40
B32_OF_D = base64.b32encode(bytes.fromhex(HEX_D)).decode()


def _release(**overrides):
    release = {
        "title": "Inception 2010 1080p BluRay",
        "size": 2_000_000_000,
        "seeders": 42,
        "leechers": 3,
        "indexer": "EXT",
        "protocol": "torrent",
    }
    release.update(overrides)
    return release


@pytest.fixture
def prowlarr(monkeypatch):
    """A fake Prowlarr; returns the list of requests it saw."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)

        if request.url.path == "/api/v1/search":
            if request.headers.get("X-Api-Key") != "SECRET":
                return httpx.Response(401)
            return httpx.Response(200, json=[
                _release(infoHash=HEX.upper()),
                _release(title="Inception 2010 720p", magnetUrl=f"magnet:?xt=urn:btih:{HEX_B}&dn=x"),
                _release(title="Inception 2010 2160p", magnetUrl=f"magnet:?xt=urn:btih:{B32_OF_D}"),
                _release(title="Inception 2010 x265", downloadUrl="http://prowlarr.test/1/download?link=abc"),
                _release(title="Inception 2010 broken", downloadUrl="http://prowlarr.test/1/download?link=dead"),
                _release(title="Inception 2010 NZB", protocol="usenet", infoHash=HEX_C),
            ])

        if request.url.path == "/1/download":
            if request.url.params.get("link") == "abc":
                return httpx.Response(301, headers={"location": f"magnet:?xt=urn:btih:{HEX_C}"})
            return httpx.Response(200, content=b"not a magnet")

        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(http_client, "_client", client)
    yield seen
    monkeypatch.setattr(http_client, "_client", None)


def _scraper(monkeypatch, url="http://prowlarr.test", key="SECRET", ids=""):
    settings = prowlarr_module.get_settings()
    monkeypatch.setattr(settings, "prowlarr_url", url)
    monkeypatch.setattr(settings, "prowlarr_api_key", key)
    monkeypatch.setattr(settings, "prowlarr_indexer_ids", ids)
    return ProwlarrScraper()


def test_hash_from_magnet():
    assert hash_from_magnet(f"magnet:?xt=urn:btih:{HEX.upper()}") == HEX
    assert hash_from_magnet(f"magnet:?dn=x&xt=urn:btih:{B32_OF_D}") == HEX_D
    assert hash_from_magnet("http://example/x") is None
    assert hash_from_magnet(None) is None


async def test_disabled_without_url_or_key(monkeypatch, prowlarr):
    assert await _scraper(monkeypatch, url="").search("Inception", media_type="movie") == []
    assert await _scraper(monkeypatch, key="").search("Inception", media_type="movie") == []
    assert prowlarr == []


async def test_search_maps_releases(monkeypatch, prowlarr):
    results = await _scraper(monkeypatch).search("Inception", media_type="movie")

    by_hash = {r.info_hash: r for r in results}
    # infoHash, hex magnet, base32 magnet, and a download link that redirects to a magnet.
    assert set(by_hash) == {HEX, HEX_B, HEX_D, HEX_C}
    # Usenet and the dead link are dropped; the C hash comes from the redirect, not the NZB.
    assert by_hash[HEX_C].title == "Inception 2010 x265"
    assert by_hash[HEX].source == "prowlarr"
    assert by_hash[HEX].indexer == "EXT"
    assert (by_hash[HEX].seeders, by_hash[HEX].leechers, by_hash[HEX].size_bytes) == (42, 3, 2_000_000_000)
    assert by_hash[HEX_B].magnet.startswith("magnet:?xt=urn:btih:")


async def test_request_uses_header_key_and_movie_category(monkeypatch, prowlarr):
    await _scraper(monkeypatch, ids="7, 12,x").search("Inception", media_type="movie")

    search = next(r for r in prowlarr if r.url.path == "/api/v1/search")
    assert "SECRET" not in str(search.url)
    assert search.headers["X-Api-Key"] == "SECRET"
    assert search.url.params.get_list("categories") == ["2000"]
    assert search.url.params.get_list("indexerIds") == ["7", "12"]
    assert search.url.params["query"] == "Inception"


async def test_series_searches_episode_and_season(monkeypatch, prowlarr):
    await _scraper(monkeypatch).search("Severance", season="2", episode="3", media_type="series")

    queries = sorted(r.url.params["query"] for r in prowlarr if r.url.path == "/api/v1/search")
    assert queries == ["Severance S02", "Severance S02E03"]
    assert all(
        r.url.params.get_list("categories") == ["5000"]
        for r in prowlarr if r.url.path == "/api/v1/search"
    )


async def test_prowlarr_errors_return_no_results(monkeypatch, prowlarr):
    results = await _scraper(monkeypatch, key="WRONG").search("Inception", media_type="movie")

    assert results == []


async def test_results_reach_stremio_through_the_aggregator(monkeypatch, prowlarr):
    from app.scrapers import aggregator

    scraper = _scraper(monkeypatch)
    monkeypatch.setattr(aggregator, "_SCRAPERS", [scraper])

    results = await aggregator.search_all("Inception", media_type="movie", year=2010)

    assert {r.info_hash for r in results} == {HEX, HEX_B, HEX_C, HEX_D}


async def test_magnets_never_carry_indexer_trackers_and_private_results_are_flagged(monkeypatch):
    passkey = "PASSKEY123"
    ygg_magnet = (
        f"magnet:?xt=urn:btih:{HEX}&dn=Film"
        f"&tr=https%3A%2F%2Ftracker.ygg.example%2F{passkey}%2Fannounce"
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/indexer":
            return httpx.Response(200, json=[
                {"id": 7, "name": "YggReborn", "privacy": "private"},
                {"id": 1, "name": "TPB", "privacy": "public"},
            ])
        if request.url.path == "/api/v1/search":
            return httpx.Response(200, json=[
                _release(title="Inception 2010 MULTi VFF 1080p", indexerId=7, indexer="YggReborn",
                         magnetUrl=ygg_magnet),
                _release(title="Inception 2010 1080p", indexerId=1, indexer="TPB", infoHash=HEX_B),
            ])
        return httpx.Response(404)

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        results = await _scraper(monkeypatch).search("Inception", media_type="movie")
    finally:
        monkeypatch.setattr(http_client, "_client", None)

    by_hash = {r.info_hash: r for r in results}
    ygg, tpb = by_hash[HEX], by_hash[HEX_B]

    assert passkey not in ygg.magnet and "ygg" not in ygg.magnet
    assert ygg.private is True
    assert "&tr=" not in ygg.magnet

    assert tpb.private is False
    assert "tracker.opentrackr.org" in tpb.magnet


async def test_indexer_list_failure_still_returns_clean_results(monkeypatch, prowlarr):
    # The shared fake answers 404 for /api/v1/indexer.
    results = await _scraper(monkeypatch).search("Inception", media_type="movie")

    assert results
    assert all(not r.private for r in results)
    assert all(r.magnet.startswith(f"magnet:?xt=urn:btih:{r.info_hash}&dn=") for r in results)


def test_private_results_get_no_p2p_stream():
    from app.api.stream_format import build_stream
    from app.models import TorrentResult

    torrent = TorrentResult(
        title="Film 2024 1080p", info_hash=HEX, magnet=f"magnet:?xt=urn:btih:{HEX}",
        source="prowlarr", private=True,
    )
    common = dict(cache_status_map={}, base_url="https://addon.example", config="c" * 32)

    assert build_stream(torrent, has_debrid=False, **common) is None
    assert build_stream(torrent, has_debrid=True, provider="realdebrid", **common)["url"].endswith(HEX)
