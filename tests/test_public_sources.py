"""Public-source cooldowns, switches and time limits; TorBox batching; log masking."""

import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app import http_client
from app.debrid.torbox import TorBoxClient
from app.logging_utils import redact_secrets
from app.main import app
from app.models import CacheStatus, TorrentResult
from app.scrapers import public_scraper, source_health
from app.scrapers.public_scraper import PublicScraper

# ---------------------------------------------------------
# COOLDOWNS
# ---------------------------------------------------------


def test_403_and_429_pause_a_source(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(source_health.time, "monotonic", lambda: clock[0])

    source_health.record_response("1337x", 403)
    source_health.record_response("nyaa", 429, "120")
    source_health.record_response("bitsearch", 429, "999999")   # capped
    source_health.record_response("tpb", 429, "Wed, 21 Oct 2026 07:28:00 GMT")  # date: default
    source_health.record_response("yts", 500)                     # not a refusal

    assert source_health.seconds_left("1337x") == source_health.COOLDOWN_FORBIDDEN
    assert source_health.seconds_left("nyaa") == 120
    assert source_health.seconds_left("bitsearch") == source_health.MAX_RETRY_AFTER
    assert source_health.seconds_left("tpb") == source_health.COOLDOWN_RATE_LIMITED
    assert source_health.is_available("yts")

    clock[0] += 121
    assert source_health.is_available("nyaa")
    assert not source_health.is_available("1337x")


async def test_session_stops_calling_a_source_after_it_refuses(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(429, headers={"retry-after": "60"})

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        async with http_client.http_session(source="nyaa") as client:
            assert (await client.get("https://nyaa.example/?q=a")).status_code == 429
            with pytest.raises(source_health.SourceCoolingDown):
                await client.get("https://nyaa.example/?q=b")
        # Untagged requests (debrid APIs, metadata) are never paused.
        async with http_client.http_session() as client:
            await client.get("https://api.example/")
    finally:
        monkeypatch.setattr(http_client, "_client", None)

    assert calls == ["/", "/"]


# ---------------------------------------------------------
# PUBLIC SCRAPER
# ---------------------------------------------------------


def _result(title, h):
    return TorrentResult(title=title, info_hash=h, magnet="magnet:?", source="tpb", seeders=1)


@pytest.fixture
def scraper(monkeypatch):
    s = PublicScraper()
    calls = {}

    def fake(name, result=None, delay=0.0):
        async def search(*args, **kwargs):
            calls[name] = args
            await asyncio.sleep(delay)
            return result or []
        return search

    monkeypatch.setattr(s, "_search_tpb", fake("tpb", [_result("Movie 2024 1080p", "a" * 40)]))
    monkeypatch.setattr(s, "_search_1337x", fake("1337x", delay=5))      # hangs
    monkeypatch.setattr(s, "_search_nyaa", fake("nyaa"))
    monkeypatch.setattr(s, "_search_bitsearch", fake("bitsearch"))
    monkeypatch.setattr(s, "_search_yts", fake("yts", [_result("Movie 2024 720p", "b" * 40)]))
    monkeypatch.setattr(s, "_search_eztv", fake("eztv"))
    monkeypatch.setattr(s, "_search_zilean", fake("zilean"))
    s._source_timeout = 0.2
    return s, calls


async def test_a_slow_source_times_out_alone(scraper):
    s, calls = scraper

    results = await s.search("Movie", imdb_id="tt1", media_type="movie")

    assert {r.info_hash for r in results} == {"a" * 40, "b" * 40}
    assert "1337x" in calls


async def test_disabled_and_cooling_sources_are_skipped(scraper, monkeypatch):
    s, calls = scraper
    monkeypatch.setattr(public_scraper.settings, "yts_enabled", False)
    source_health.record_response("tpb", 403)

    await s.search("Movie", imdb_id="tt1", media_type="movie")

    assert "yts" not in calls and "tpb" not in calls
    assert "nyaa" in calls


async def test_nyaa_gets_one_query(scraper):
    s, calls = scraper

    await s.search("Show", imdb_id="tt1", season="1", episode="2", media_type="series")

    assert calls["nyaa"] == (["Show"],)


# ---------------------------------------------------------
# TORBOX BATCHING
# ---------------------------------------------------------


async def test_torbox_checks_large_lists_in_batches(monkeypatch):
    hashes = [f"{i:040x}" for i in range(255)]
    seen = []

    def handler(request):
        batch = request.url.params["hash"].split(",")
        seen.append(len(batch))
        if hashes[200] in batch:
            return httpx.Response(414)
        return httpx.Response(200, json={"data": [{"hash": batch[0]}]})

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        status = await TorBoxClient("k").check_cache(hashes)
    finally:
        monkeypatch.setattr(http_client, "_client", None)

    assert sorted(seen) == [55, 100, 100]
    assert status[hashes[0]] == CacheStatus.CACHED
    assert status[hashes[1]] == CacheStatus.NOT_CACHED
    assert status[hashes[100]] == CacheStatus.CACHED
    # Only the failed batch is unknown.
    assert status[hashes[200]] == CacheStatus.UNKNOWN
    assert status[hashes[254]] == CacheStatus.UNKNOWN
    assert len(status) == 255


# ---------------------------------------------------------
# LOGS / UNCONFIGURED INSTALLS
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        (
            'GET /eyJwcm92aWRlcnMiOlt7ImFwaV9rZXkiOiJTRUNSRVQifV19/stream/movie/tt1.json HTTP/1.1',
            "GET /eyJwcm.../stream/movie/tt1.json HTTP/1.1",
        ),
        ("GET /d27f271f/stream/movie/tt1.json", "GET /d27f27.../stream/movie/tt1.json"),
        ("GET /0123456789abcdef0123456789abcdef/manifest.json", "GET /012345.../manifest.json"),
        ("GET /stream/movie/tt1.json", "GET /stream/movie/tt1.json"),
        ("GET /static/settings.js", "GET /static/settings.js"),
        # Hosts in outbound request logs are left alone ...
        (
            "GET https://comet.forthewizards.uk/stream/movie/tt1.json",
            "GET https://comet.forthewizards.uk/stream/movie/tt1.json",
        ),
        # ... but a config in another addon's URL path is still masked.
        (
            "GET https://comet.example/eyJkZWJyaWRBcGlLZXkiOiJTRUNSRVQifQ/stream/movie/tt1.json",
            "GET https://comet.example/eyJkZW.../stream/movie/tt1.json",
        ),
    ],
)
def test_access_logs_never_show_a_full_config(line, expected):
    assert redact_secrets(line) == expected


def test_bare_manifest_asks_for_configuration_and_streams_explain_it():
    client = TestClient(app)

    manifest = client.get("/manifest.json").json()
    assert manifest["behaviorHints"] == {"configurable": True, "configurationRequired": True}

    stream = client.get("/stream/movie/tt0947802.json")
    assert stream.status_code == 200
    (only,) = stream.json()["streams"]
    assert only["externalUrl"].endswith("/configure")
    assert "Set up Cauldron" in only["title"]


def test_each_public_request_gets_a_third_of_the_site_limit():
    s = PublicScraper()

    assert s.timeout == pytest.approx(s._source_timeout / 3)


async def test_prowlarr_timeout_is_logged_clearly(monkeypatch, caplog):
    from app.scrapers import prowlarr as prowlarr_module

    def handler(request):
        if request.url.path == "/api/v1/search":
            raise httpx.ReadTimeout("", request=request)
        return httpx.Response(200, json=[])

    settings = prowlarr_module.get_settings()
    monkeypatch.setattr(settings, "prowlarr_url", "http://prowlarr.test")
    monkeypatch.setattr(settings, "prowlarr_api_key", "KEY")
    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    try:
        results = await prowlarr_module.ProwlarrScraper().search("Movie", media_type="movie")
    finally:
        monkeypatch.setattr(http_client, "_client", None)

    assert results == []
    assert "timed out" in caplog.text and "PROWLARR_INDEXER_IDS" in caplog.text
