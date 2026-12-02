"""v0.9.13: rate limits per config for addon requests, exempt IPs, and a
notice for configs that no longer exist."""

import base64
import json

import pytest
from fastapi.testclient import TestClient

from app import rate_limit
from app.api import stremio
from app.main import app
from app.rate_limit import RateLimitMiddleware


@pytest.fixture
def limits(monkeypatch):
    settings = rate_limit.get_settings()
    monkeypatch.setattr(settings, "redis_url", None)
    rate_limit._memory_counters.clear()

    def set_limits(per_minute=2, per_ip=100, exempt=""):
        monkeypatch.setattr(settings, "rate_limit_per_minute", per_minute)
        monkeypatch.setattr(settings, "rate_limit_per_ip_per_minute", per_ip)
        monkeypatch.setattr(settings, "rate_limit_exempt_ips", exempt)

    set_limits()
    return set_limits


async def _call(path, ip="203.0.113.9"):
    sent = []

    async def downstream(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": path, "client": (ip, 1), "headers": []}
    await RateLimitMiddleware(downstream)(scope, receive, send)
    return sent[0]["status"]


def _inline(providers):
    raw = json.dumps({"providers": providers}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


async def test_addon_requests_are_limited_per_config_not_per_ip(limits):
    # One AIOStreams server, many users: each config has its own limit.
    for config in ("a" * 32, "b" * 32, "c" * 32):
        assert await _call(f"/{config}/stream/movie/tt1.json") == 200
        assert await _call(f"/{config}/manifest.json") == 200
        assert await _call(f"/{config}/playback/torbox/{'0' * 40}") == 429


async def test_per_ip_ceiling_still_applies_to_addon_requests(limits):
    limits(per_minute=100, per_ip=3)
    codes = [await _call(f"/{c * 32}/stream/movie/tt1.json") for c in "abcd"]
    assert codes == [200, 200, 200, 429]


async def test_inline_configs_with_keys_are_limited_per_config(limits):
    config = _inline([{"provider": "torbox", "api_key": "secret"}])
    codes = [await _call(f"/{config}/stream/movie/tt1.json") for _ in range(3)]
    assert codes == [200, 200, 429]
    # The key never appears in a counter name.
    assert not any("secret" in key or config in key for key in rate_limit._memory_counters)


async def test_keyless_inline_configs_only_count_per_ip(limits):
    # The same URL for every P2P user of an aggregator: no shared per-config limit.
    config = _inline([])
    codes = [await _call(f"/{config}/stream/movie/tt1.json") for _ in range(10)]
    assert codes == [200] * 10


async def test_other_pages_stay_per_ip(limits):
    codes = [await _call("/configure") for _ in range(3)]
    assert codes == [200, 200, 429]
    # The bare unconfigured /stream route isn't a config.
    codes = [await _call("/stream/movie/tt1.json", ip="203.0.113.50") for _ in range(3)]
    assert codes == [200, 200, 429]


async def test_exempt_ips_and_subnets_are_never_limited(limits):
    limits(per_minute=1, per_ip=1, exempt="198.51.100.0/24, 2001:db8::1, not-an-ip")
    for _ in range(5):
        assert await _call("/configure", ip="198.51.100.20") == 200
        assert await _call(f"/{'a' * 32}/stream/movie/tt1.json", ip="2001:db8::1") == 200
    assert await _call("/configure", ip="203.0.113.1") == 200
    assert await _call("/configure", ip="203.0.113.1") == 429


def test_missing_config_returns_a_notice_instead_of_404(monkeypatch):
    monkeypatch.setattr(stremio, "load_config", lambda config: None)
    monkeypatch.setattr(rate_limit.get_settings(), "rate_limit_per_minute", 0)
    monkeypatch.setattr(rate_limit.get_settings(), "rate_limit_per_ip_per_minute", 0)

    response = TestClient(app).get(f"/{'e' * 32}/stream/series/tt1519931:5:19.json")

    assert response.status_code == 200
    streams = response.json()["streams"]
    assert len(streams) == 1
    assert streams[0]["name"] == "🧙 Cauldron"
    assert "no longer exists" in streams[0]["title"]
    assert streams[0]["externalUrl"].endswith("/configure")
