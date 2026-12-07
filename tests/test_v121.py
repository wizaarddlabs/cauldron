"""v1.2.1: pause sites that are down; movie IDs with an episode suffix."""

import httpx
import pytest

from app import http_client
from app.api.metadata import resolve_media
from app.http_client import http_session
from app.scrapers import source_health


@pytest.fixture(autouse=True)
def clean():
    source_health.reset()
    yield
    source_health.reset()


@pytest.fixture
def fake(monkeypatch):
    def use(handler):
        monkeypatch.setattr(
            http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler))
        )

    yield use
    monkeypatch.setattr(http_client, "_client", None)


async def test_two_cloudflare_522s_pause_the_site(fake):
    fake(lambda request: httpx.Response(522))
    async with http_session(source="corsaro-test") as client:
        await client.get("https://example.test/a")
        assert source_health.is_available("corsaro-test")
        await client.get("https://example.test/b")
    assert not source_health.is_available("corsaro-test")
    with pytest.raises(source_health.SourceCoolingDown):
        async with http_session(source="corsaro-test") as client:
            await client.get("https://example.test/c")


async def test_two_timeouts_pause_the_site(fake):
    def handler(request):
        raise httpx.ConnectTimeout("slow", request=request)

    fake(handler)
    async with http_session(source="slow-test") as client:
        for _ in range(2):
            with pytest.raises(httpx.TimeoutException):
                await client.get("https://example.test/")
    assert not source_health.is_available("slow-test")


async def test_an_answer_between_failures_resets_the_count(fake):
    codes = iter([522, 200, 522])
    fake(lambda request: httpx.Response(next(codes)))
    async with http_session(source="flaky-test") as client:
        for _ in range(3):
            await client.get("https://example.test/")
    assert source_health.is_available("flaky-test")


async def test_movie_id_with_episode_suffix_resolves_by_imdb_id(fake):
    seen = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"meta": {"name": "Ghostbusters", "year": "1984"}})

    fake(handler)
    media = await resolve_media("movie", "tt0087056:1:1")
    assert seen == ["/meta/movie/tt0087056.json"]
    assert media["imdb_id"] == "tt0087056"
    assert media["title"] == "Ghostbusters"
