"""Per-IP rate limiting."""

import pytest
from fastapi.testclient import TestClient

from app import rate_limit
from app.main import app
from app.rate_limit import RateLimitMiddleware


@pytest.fixture
def limits(monkeypatch):
    settings = rate_limit.get_settings()
    monkeypatch.setattr(settings, "redis_url", None)

    def set_limits(per_minute=3, generate_per_hour=2):
        monkeypatch.setattr(settings, "rate_limit_per_minute", per_minute)
        monkeypatch.setattr(settings, "rate_limit_generate_per_hour", generate_per_hour)

    set_limits()
    return set_limits


def test_requests_over_the_limit_get_429_with_retry_after(limits):
    client = TestClient(app)

    assert [client.get("/manifest.json").status_code for _ in range(3)] == [200, 200, 200]

    blocked = client.get("/manifest.json", headers={"Origin": "https://web.stremio.com"})
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["retry-after"]) <= 60
    assert "Too many requests" in blocked.json()["detail"]
    # CORS wraps the limiter, so Stremio Web can read the 429.
    assert blocked.headers.get("access-control-allow-origin")


def test_health_checks_and_static_files_are_not_counted(limits):
    client = TestClient(app)

    for _ in range(10):
        assert client.get("/health").status_code == 200

    assert client.get("/manifest.json").status_code == 200


def test_generate_has_its_own_stricter_limit(limits, monkeypatch):
    limits(per_minute=100, generate_per_hour=2)
    from app.web import routes as web_routes

    monkeypatch.setattr(web_routes, "save_config", lambda data: "0" * 32, raising=False)
    client = TestClient(app, follow_redirects=False)
    form = {"provider": "p2p"}

    codes = [client.post("/generate", data=form).status_code for _ in range(3)]

    assert codes[:2] != [429, 429] and 429 not in codes[:2]
    assert codes[2] == 429
    # Other pages are still within the general limit.
    assert client.get("/manifest.json").status_code == 200


def test_zero_turns_limits_off(limits):
    limits(per_minute=0, generate_per_hour=0)
    client = TestClient(app)

    assert all(client.get("/manifest.json").status_code == 200 for _ in range(20))


async def _call(scope):
    sent = []

    async def downstream(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def receive():
        return {"type": "http.request", "body": b""}

    async def send(message):
        sent.append(message)

    await RateLimitMiddleware(downstream)(scope, receive, send)
    return sent[0]["status"]


def _scope(ip, headers=()):
    return {"type": "http", "method": "GET", "path": "/search", "client": (ip, 1234),
            "headers": list(headers)}


async def test_limits_are_per_ip(limits):
    limits(per_minute=1)

    assert await _call(_scope("203.0.113.1")) == 200
    assert await _call(_scope("203.0.113.1")) == 429
    assert await _call(_scope("203.0.113.2")) == 200


async def test_untrusted_proxy_is_never_throttled_as_one_client(limits, caplog):
    # A private-address peer sending X-Forwarded-For that Uvicorn didn't trust
    # (FORWARDED_ALLOW_IPS not set): all users would share its IP.
    limits(per_minute=1)
    proxied = _scope("172.18.0.5", [(b"x-forwarded-for", b"198.51.100.7")])

    assert [await _call(proxied) for _ in range(5)] == [200] * 5
    assert "FORWARDED_ALLOW_IPS" in caplog.text

    # With the proxy trusted, Uvicorn has already put the real client IP in
    # place (it appears in X-Forwarded-For): limits apply per client, LAN
    # clients included.
    trusted = _scope("192.168.1.20", [(b"x-forwarded-for", b"192.168.1.20")])
    assert [await _call(trusted) for _ in range(2)] == [200, 429]

    # A public client can't use the header to dodge its own limit.
    spoofed = _scope("8.8.8.8", [(b"x-forwarded-for", b"1.2.3.4")])
    assert [await _call(spoofed) for _ in range(2)] == [200, 429]
