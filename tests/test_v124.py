"""v1.2.4: Prowlarr indexers that fail are named with Prowlarr's reason and skipped."""

import httpx
import pytest

from app import http_client
from app.scrapers import prowlarr as prowlarr_module
from app.scrapers import source_health

GOOD = "a" * 40
INDEXERS = [
    {"id": 1, "name": "Works", "enable": True, "protocol": "torrent"},
    {"id": 6, "name": "Uindex", "enable": True, "protocol": "torrent"},
]
REASON = "Search failed due to errors: Unable to connect to indexer"


@pytest.fixture
def prowlarr(monkeypatch):
    settings = prowlarr_module.get_settings()
    monkeypatch.setattr(settings, "prowlarr_url", "http://prowlarr.test")
    monkeypatch.setattr(settings, "prowlarr_api_key", "KEY")
    monkeypatch.setattr(settings, "prowlarr_indexer_ids", "")
    seen = []

    def handler(request):
        if request.url.path == "/api/v1/indexer":
            return httpx.Response(200, json=INDEXERS)
        ids = request.url.params.get_list("indexerIds")
        seen.append(ids)
        if ids == ["6"]:
            return httpx.Response(400, json={"message": REASON})
        return httpx.Response(200, json=[
            {"title": "Show S01E01 1080p", "infoHash": GOOD, "protocol": "torrent"},
        ])

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    yield seen
    monkeypatch.setattr(http_client, "_client", None)


async def test_failing_indexer_is_logged_once_with_prowlarrs_reason(prowlarr, caplog):
    results = await prowlarr_module.ProwlarrScraper().search(
        "Show", season="1", episode="1", media_type="series"
    )

    assert {r.info_hash for r in results} == {GOOD}
    failures = [r for r in caplog.records if "failed for" in r.getMessage()]
    assert len(failures) == 1
    assert "Uindex (HTTP 400: " + REASON + ")" in failures[0].getMessage()


async def test_failing_indexer_is_skipped_after_two_failures(prowlarr):
    scraper = prowlarr_module.ProwlarrScraper()
    await scraper.search("Show", season="1", episode="1", media_type="series")
    assert not source_health.is_available("prowlarr Uindex")

    prowlarr.clear()
    await scraper.search("Show", season="1", episode="2", media_type="series")
    assert all(ids == ["1"] for ids in prowlarr)


@pytest.mark.parametrize(
    "response, expected",
    [
        (httpx.Response(400, json={"message": "Bad"}), "Bad"),
        (httpx.Response(400, json=[{"errorMessage": "Query is required"}]), "Query is required"),
        (httpx.Response(500, text="<html>  oops\n</html>"), "<html> oops </html>"),
        (httpx.Response(400, text="x" * 300), "x" * 200 + "..."),
    ],
)
def test_error_message(response, expected):
    assert prowlarr_module._error_message(response) == expected
