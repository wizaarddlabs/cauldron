"""Prowlarr link-lookup deadline, HEAD /, missing-key notice."""

import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app import http_client
from app.api import stremio
from app.main import app
from app.scrapers import prowlarr as prowlarr_module

CONFIG_ID = "0123456789abcdef0123456789abcdef"
READY, QUICK, SLOW = "a" * 40, "b" * 40, "c" * 40


async def test_prowlarr_keeps_results_when_link_lookups_run_past_the_deadline(monkeypatch):
    async def handler(request):
        if request.url.path == "/api/v1/indexer":
            return httpx.Response(200, json=[])
        if request.url.path == "/api/v1/search":
            return httpx.Response(200, json=[
                {"title": "Movie 2024 1080p", "infoHash": READY, "protocol": "torrent"},
                {"title": "Movie 2024 720p", "downloadUrl": "http://prowlarr.test/2/download?link=quick",
                 "protocol": "torrent"},
                {"title": "Movie 2024 2160p", "downloadUrl": "http://prowlarr.test/2/download?link=slow",
                 "protocol": "torrent"},
            ])
        if request.url.params.get("link") == "quick":
            return httpx.Response(301, headers={"location": f"magnet:?xt=urn:btih:{QUICK}"})
        await asyncio.sleep(5)  # LimeTorrents-style details-page fetch
        return httpx.Response(301, headers={"location": f"magnet:?xt=urn:btih:{SLOW}"})

    settings = prowlarr_module.get_settings()
    monkeypatch.setattr(settings, "prowlarr_url", "http://prowlarr.test")
    monkeypatch.setattr(settings, "prowlarr_api_key", "KEY")
    monkeypatch.setattr(settings, "scrape_timeout_seconds", 2.5)  # 0.5s budget
    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    started = time.perf_counter()
    try:
        results = await prowlarr_module.ProwlarrScraper().search("Movie", media_type="movie")
    finally:
        monkeypatch.setattr(http_client, "_client", None)

    assert {r.info_hash for r in results} == {READY, QUICK}
    assert time.perf_counter() - started < 2


@pytest.mark.parametrize("method", ["get", "head"])
def test_home_page_answers_head_for_uptime_monitors(method):
    assert getattr(TestClient(app), method)("/").status_code == 200


@pytest.fixture
def stream_with(monkeypatch):
    async def resolve(type_, id_):
        return {"type": "movie", "imdb_id": "tt1", "title": "Movie", "year": 2024,
                "aliases": [], "season": None, "episode": None}

    async def search_all(*args, **kwargs):
        return []

    monkeypatch.setattr(stremio, "resolve_media", resolve)
    monkeypatch.setattr(stremio, "search_all", search_all)

    def get(cfg):
        monkeypatch.setattr(stremio, "load_config", lambda _: cfg)
        return TestClient(app).get(f"/{CONFIG_ID}/stream/movie/tt1.json").json()["streams"]

    return get


def test_missing_debrid_key_is_shown_to_the_user(stream_with):
    streams = stream_with({"provider": "premiumize", "api_key": None, "providers": []})

    assert len(streams) == 1
    assert "Premiumize API key is missing" in streams[0]["title"]
    assert streams[0]["externalUrl"].endswith("/configure")


@pytest.mark.parametrize(
    "cfg",
    [
        {"provider": "p2p", "api_key": None, "providers": []},
        {"provider": "premiumize", "api_key": "k", "providers": [{"provider": "premiumize", "api_key": "k"}]},
    ],
)
def test_no_notice_for_p2p_or_working_configs(stream_with, cfg):
    assert stream_with(cfg) == []
