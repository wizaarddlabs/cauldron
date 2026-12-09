"""v1.2.3: Prowlarr searched per indexer, IMDb title fallback."""

import httpx
import pytest
from fastapi import HTTPException

from app import http_client
from app.api.metadata import resolve_media
from app.cache import store
from app.scrapers import prowlarr as prowlarr_module
from app.scrapers import source_health

FAST, OTHER = "a" * 40, "b" * 40
INDEXERS = [
    {"id": 1, "name": "Fast", "enable": True, "protocol": "torrent", "privacy": "public"},
    {"id": 2, "name": "Slow", "enable": True, "protocol": "torrent", "privacy": "public"},
    {"id": 3, "name": "Off", "enable": False, "protocol": "torrent", "privacy": "public"},
    {"id": 4, "name": "Usenet", "enable": True, "protocol": "usenet", "privacy": "public"},
]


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
        if ids == ["2"]:
            raise httpx.ReadTimeout("slow indexer", request=request)
        info_hash = FAST if ids == ["1"] else OTHER
        return httpx.Response(200, json=[
            {"title": "Movie 2024 1080p", "infoHash": info_hash, "protocol": "torrent"},
        ])

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    yield seen
    monkeypatch.setattr(http_client, "_client", None)


async def test_slow_indexer_loses_only_its_own_results(prowlarr, caplog):
    results = await prowlarr_module.ProwlarrScraper().search("Movie", media_type="movie")

    assert {r.info_hash for r in results} == {FAST}
    assert sorted(prowlarr) == [["1"], ["2"]]  # disabled and usenet indexers skipped
    assert "Slow" in caplog.text and "didn't answer" in caplog.text


async def test_indexer_that_keeps_timing_out_is_skipped(prowlarr):
    scraper = prowlarr_module.ProwlarrScraper()
    await scraper.search("Movie", media_type="movie")
    await scraper.search("Movie", media_type="movie")
    assert not source_health.is_available("prowlarr Slow")

    prowlarr.clear()
    results = await scraper.search("Movie", media_type="movie")
    assert prowlarr == [["1"]]
    assert {r.info_hash for r in results} == {FAST}


async def test_prowlarr_indexer_ids_still_limit_the_search(prowlarr, monkeypatch):
    monkeypatch.setattr(prowlarr_module.get_settings(), "prowlarr_indexer_ids", "1")
    await prowlarr_module.ProwlarrScraper().search("Movie", media_type="movie")
    assert prowlarr == [["1"]]


@pytest.fixture
def meta_sources(monkeypatch):
    monkeypatch.setattr(store.settings, "redis_url", None)
    monkeypatch.setattr(store.settings, "disable_cache", False)
    monkeypatch.setattr(store, "_redis_client", None)
    store._memory_store.clear()
    state = {"cinemeta": {"meta": {}}, "imdb": None, "calls": []}

    def handler(request):
        state["calls"].append(request.url.host)
        if "cinemeta" in request.url.host:
            if state["cinemeta"] is None:
                raise httpx.ReadTimeout("slow", request=request)
            return httpx.Response(200, json=state["cinemeta"])
        return httpx.Response(200, json=state["imdb"] or {"d": []})

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    yield state
    monkeypatch.setattr(http_client, "_client", None)
    store._memory_store.clear()


IMDB_HIT = {"d": [
    {"id": "tt9999999", "l": "Something Else", "y": 2001},
    {"id": "tt50252733", "l": "Brand New Show", "y": 2026, "q": "TV series"},
]}


async def test_imdb_names_a_title_cinemeta_does_not_have_yet(meta_sources):
    meta_sources["imdb"] = IMDB_HIT
    media = await resolve_media("series", "tt50252733:1:1")
    assert (media["title"], media["year"], media["season"], media["episode"]) == (
        "Brand New Show", 2026, 1, 1,
    )


async def test_imdb_answers_while_cinemeta_is_down(meta_sources):
    meta_sources["cinemeta"] = None
    meta_sources["imdb"] = IMDB_HIT
    media = await resolve_media("series", "tt50252733:1:1")
    assert media["title"] == "Brand New Show"

    meta_sources["calls"].clear()
    await resolve_media("series", "tt50252733:1:2")
    assert not any("imdb" in host for host in meta_sources["calls"])  # cached


async def test_no_title_anywhere_is_still_a_404(meta_sources):
    with pytest.raises(HTTPException) as exc:
        await resolve_media("series", "tt50252733:1:1")
    assert exc.value.status_code == 404


async def test_cinemeta_title_skips_imdb(meta_sources):
    meta_sources["cinemeta"] = {"meta": {"name": "Moon", "year": "2009"}}
    media = await resolve_media("movie", "tt1182345")
    assert media["title"] == "Moon"
    assert not any("imdb" in host for host in meta_sources["calls"])
