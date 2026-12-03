import httpx
import pytest

from app.debrid import torrin
from app.debrid.torrin import TorrinClient
from app.models import CacheStatus


class FakeAsyncClient:
    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc_value, traceback):
        return False

    async def get(self, url, headers=None):
        if url.endswith("/torrents"):
            return httpx.Response(
                200,
                json=[
                    {
                        "filename": "Movie.2025.1080p.mkv",
                        "hash": "A" * 40,
                        "bytes": 123,
                        "status": "downloaded",
                    },
                    {"filename": "invalid", "hash": "bad"},
                ],
                request=httpx.Request("GET", url),
            )

        raise AssertionError(f"unexpected GET {url}")

    async def post(self, url, headers=None, json=None):
        assert url.endswith("/api/availability")
        hashes = json["hashes"]
        return httpx.Response(
            200,
            json=self.answer(hashes),
            request=httpx.Request("POST", url),
        )

    @staticmethod
    def answer(hashes):
        return {
            "data": [
                {"hash": hashes[0], "cached": True},
                {"hash": hashes[1], "cached": False},
            ]
        }


@pytest.mark.asyncio
async def test_torrin_cache_status_parses_availability(monkeypatch):
    monkeypatch.setattr(torrin, "http_session", FakeAsyncClient)

    result = await TorrinClient("key").check_cache(["c" * 40, "b" * 40])

    assert result == {
        "c" * 40: CacheStatus.CACHED,
        "b" * 40: CacheStatus.NOT_CACHED,
    }


@pytest.mark.parametrize(
    "answer",
    [
        lambda hashes: {h: {} for h in hashes},
        lambda hashes: {"data": {h: "unknown" for h in hashes}},
        lambda hashes: {"error": "nope"},
    ],
)
@pytest.mark.asyncio
async def test_torrin_unclear_answer_is_unknown_unless_in_library(monkeypatch, answer):
    class Unclear(FakeAsyncClient):
        pass

    Unclear.answer = staticmethod(answer)
    monkeypatch.setattr(torrin, "http_session", Unclear)

    result = await TorrinClient("key").check_cache(["A" * 40, "c" * 40])

    assert result == {
        "a" * 40: CacheStatus.CACHED,
        "c" * 40: CacheStatus.UNKNOWN,
    }


@pytest.mark.asyncio
async def test_torrin_account_search_maps_recent_torrents(monkeypatch):
    monkeypatch.setattr(torrin, "http_session", FakeAsyncClient)

    results = await TorrinClient("key").search_account()

    assert len(results) == 1
    assert results[0].title == "Movie.2025.1080p.mkv"
    assert results[0].source == "torrin-account"
    assert results[0].size_bytes == 123
