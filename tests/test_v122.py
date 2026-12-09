"""v1.2.2: cached Cinemeta titles, Cinemeta outages, censored titles, rejected keys."""

import httpx
import pytest
from fastapi import HTTPException

from app import http_client
from app.api import stremio
from app.api.metadata import resolve_media
from app.cache import store
from app.debrid.torbox import TorBoxClient
from app.models import TorrentResult
from app.scrapers.title_matching import result_matches_request

CATS = "Don't F**k with Cats: Hunting an Internet Killer"


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(store.settings, "redis_url", None)
    monkeypatch.setattr(store.settings, "disable_cache", False)
    monkeypatch.setattr(store, "_redis_client", None)
    store._memory_store.clear()

    def use(handler):
        monkeypatch.setattr(
            http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )

    yield use
    monkeypatch.setattr(http_client, "_client", None)
    store._memory_store.clear()


async def test_cinemeta_titles_are_cached(fake):
    calls = []

    def handler(request):
        calls.append(request.url.path)
        return httpx.Response(200, json={"meta": {"name": "Moon", "year": "2009"}})

    fake(handler)
    first = await resolve_media("movie", "tt1182345")
    second = await resolve_media("movie", "tt1182345")
    assert first["title"] == second["title"] == "Moon"
    assert len(calls) == 1


async def test_cinemeta_timeout_is_a_502_without_caching(fake):
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    fake(handler)
    with pytest.raises(HTTPException) as exc:
        await resolve_media("movie", "tt29634374")
    assert exc.value.status_code == 502
    assert not store._memory_store


async def test_stream_answers_no_streams_when_cinemeta_is_down(monkeypatch):
    async def down(type_, id_):
        raise HTTPException(status_code=502, detail="down")

    monkeypatch.setattr(stremio, "resolve_media", down)
    monkeypatch.setattr(stremio, "_decode_config", lambda config: {"provider": "p2p"}, raising=False)
    result = await stremio._stream(None, "cfg", "movie", "tt29634374")
    assert result == {"streams": []}


def _match(title, source="comet", query=CATS):
    result = TorrentResult(title=title, info_hash="a" * 40, magnet="m", source=source)
    return result_matches_request(result, query, "series", "1", "1", aliases=[], year=2019)


@pytest.mark.parametrize(
    "title",
    [
        "Dont.F**k.With.Cats.Hunting.an.Internet.Killer.S01E01.1080p",
        "Dont.Fk.with.Cats.Hunting.an.Internet.Killer.S01E01.720p",
        "Dont.Fuck.With.Cats.Hunting.An.Internet.Killer.S01E01.1080p",
        "Dont.F*ck.With.Cats.Hunting.An.Internet.Killer.S01E01.1080p",
    ],
)
def test_censored_words_match_however_they_are_written(title):
    assert _match(title, source="knaben")


def test_release_without_subtitle_matches_from_id_backed_sources_only():
    assert _match("Don't F**k With Cats S01E01 1080p", source="comet")
    assert not _match("Don't F**k With Cats S01E01 1080p", source="knaben")


def test_one_word_main_title_is_not_enough():
    assert not _match("Dexter S01E01 1080p", query="Dexter: Resurrection")


async def test_torbox_marks_a_rejected_key(fake):
    fake(lambda request: httpx.Response(401, json={"error": "BAD_TOKEN"}))
    client = TorBoxClient("expired")
    statuses = await client.check_cache(["a" * 40])
    assert client.key_rejected
    assert set(statuses.values()) == {stremio.CacheStatus.UNKNOWN}


def test_rejected_key_notice_names_the_provider():
    notice = stremio._rejected_key_notice("TorBox")
    assert "TorBox rejected your API key" in notice["title"]
    assert notice["externalUrl"].endswith("/configure")
