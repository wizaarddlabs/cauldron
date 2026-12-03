import json

"""Cinemeta redirects; batched Premiumize / Torrin cache checks."""

import httpx
import pytest

from app import http_client
from app.api.metadata import resolve_media
from app.debrid.premiumize import PremiumizeClient
from app.debrid.torrin import TorrinClient
from app.models import CacheStatus

HASHES = [f"{i:040x}" for i in range(245)]


@pytest.fixture
def fake(monkeypatch):
    def use(handler):
        monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    yield use
    monkeypatch.setattr(http_client, "_client", None)


async def test_cinemeta_redirect_is_followed(fake):
    def handler(request):
        if request.url.host == "v3-cinemeta.strem.io":
            return httpx.Response(
                307, headers={"location": "https://cinemeta-live.strem.io" + request.url.path}
            )
        return httpx.Response(200, json={"meta": {"name": "Clayface", "year": "2026"}})

    fake(handler)

    media = await resolve_media("movie", "tt34890576")

    assert media["title"] == "Clayface"
    assert media["year"] == 2026


async def test_premiumize_checks_in_batches_and_isolates_failures(fake):
    sizes = []

    def handler(request):
        items = request.url.params.get_list("items[]")
        sizes.append(len(items))
        if f"magnet:?xt=urn:btih:{HASHES[200]}" in items:
            return httpx.Response(414)
        return httpx.Response(200, json={"response": [True] + [False] * (len(items) - 1)})

    fake(handler)

    status = await PremiumizeClient("k").check_cache(HASHES)

    assert sorted(sizes) == [45, 50, 50, 50, 50]
    assert status[HASHES[0]] == CacheStatus.CACHED
    assert status[HASHES[1]] == CacheStatus.NOT_CACHED
    assert status[HASHES[200]] == CacheStatus.UNKNOWN   # failed batch only
    assert status[HASHES[150]] == CacheStatus.CACHED
    assert len(status) == 245


async def test_torrin_checks_in_batches(fake):
    lengths = []

    def handler(request):
        if request.url.path.endswith("/rest/1.0/torrents"):
            return httpx.Response(200, json=[])
        assert request.url.path.endswith("/api/availability")
        lengths.append(len(json.loads(request.content)["hashes"]))
        return httpx.Response(200, json={})

    fake(handler)

    status = await TorrinClient("k").check_cache(HASHES)

    assert sorted(lengths) == [45, 100, 100]
    assert len(status) == 245
