"""
Rate limiting, per user config and per client IP.

Fixed-window limits:

    RATE_LIMIT_PER_MINUTE        addon requests (/{config}/manifest.json,
                                 /stream, /playback) per user config, and
                                 every other request per client IP
                                 (default 120 per minute)
    RATE_LIMIT_PER_IP_PER_MINUTE addon requests per client IP, all configs
                                 together (default 3000 per minute)
    RATE_LIMIT_GENERATE_PER_HOUR addon configs created through POST /generate
                                 per client IP (default 20 per hour)

Addon requests are counted per config because aggregators such as AIOStreams
call Cauldron from their own server for all their users, who would otherwise
share one per-IP limit. Inline configs without a debrid key are identical for
everyone using them, so only the per-IP limit applies to those. Addresses or
subnets in RATE_LIMIT_EXEMPT_IPS are never limited.

Set a limit to 0 to turn it off. Counters live in Redis when REDIS_URL is
set, so they hold across workers and restarts; otherwise in memory.
Requests over a limit get 429 with a Retry-After header.

Behind a reverse proxy the client IP comes from X-Forwarded-For, which
Uvicorn only trusts from the addresses in FORWARDED_ALLOW_IPS. If a request
arrives from a private address carrying X-Forwarded-For that Uvicorn did not
trust, every user would share the proxy's IP, so the request is not limited
and a warning is logged once: a misconfigured proxy never throttles
everyone together.
"""

from __future__ import annotations

import hashlib
import ipaddress
import json
import logging
import re
import time

from app.config import get_settings
from app.config_store import decode_inline_config

logger = logging.getLogger(__name__)

_EXEMPT_PATHS = {"/health", "/ready", "/favicon.ico"}
_EXEMPT_PREFIXES = ("/static/",)

# Addon requests: the first path segment is the user's config.
_CONFIG_PATH = re.compile(r"^/([^/]+)/(?:manifest\.json$|stream/|playback/)")

# (limit setting, window seconds) per bucket.
_BUCKETS = {
    "requests": ("rate_limit_per_minute", 60),
    "config": ("rate_limit_per_minute", 60),
    "addon_ip": ("rate_limit_per_ip_per_minute", 60),
    "generate": ("rate_limit_generate_per_hour", 3600),
}

_memory_counters: dict[str, tuple[int, int]] = {}
_redis_client = None
_warned_untrusted_proxy = False


def _redis():
    global _redis_client
    url = get_settings().redis_url
    if _redis_client is None and url:
        import redis.asyncio as redis

        _redis_client = redis.from_url(url, decode_responses=True)
    return _redis_client


async def _hit(key: str, window: int) -> int:
    """Count one request against ``key``; returns the window's count so far."""

    client = _redis()
    if client is not None:
        try:
            async with client.pipeline(transaction=True) as pipe:
                pipe.incr(key)
                pipe.expire(key, window + 5)
                count, _ = await pipe.execute()
            return int(count)
        except Exception as exc:
            logger.debug("Rate limit counter in Redis failed, using memory: %s", exc)

    now = int(time.time())
    window_index = now // window
    stored_window, count = _memory_counters.get(key, (window_index, 0))
    count = count + 1 if stored_window == window_index else 1
    _memory_counters[key] = (window_index, count)

    # Keep the in-memory table from growing without bound.
    if len(_memory_counters) > 50_000:
        _memory_counters.clear()

    return count


def _shared_inline_config(config: str) -> bool:
    """An inline config with no debrid key: the same URL for everyone using it."""

    data = decode_inline_config(config)
    if data is None:
        return False

    return not any(
        isinstance(account, dict) and str(account.get("api_key") or "").strip()
        for account in data.get("providers") or []
    )


def _buckets_for(method: str, path: str, client_ip: str) -> list[tuple[str, str]]:
    """(bucket, counter key) pairs this request counts against."""

    if path in _EXEMPT_PATHS or path.startswith(_EXEMPT_PREFIXES):
        return []

    match = _CONFIG_PATH.match(path)
    if match:
        config = match.group(1)
        buckets = [("addon_ip", client_ip)]
        if not _shared_inline_config(config):
            # Hashed: inline configs carry debrid keys, which don't belong
            # in Redis key names.
            digest = hashlib.sha256(config.encode("utf-8")).hexdigest()[:24]
            buckets.append(("config", digest))
        return buckets

    buckets = [("requests", client_ip)]
    if method == "POST" and path.rstrip("/") == "/generate":
        buckets.append(("generate", client_ip))
    return buckets


_exempt_cache: tuple[str, list] = ("", [])


def _exempt_networks() -> list:
    global _exempt_cache
    raw = get_settings().rate_limit_exempt_ips or ""
    if raw != _exempt_cache[0]:
        networks = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            try:
                networks.append(ipaddress.ip_network(part, strict=False))
            except ValueError:
                logger.warning("Ignoring invalid RATE_LIMIT_EXEMPT_IPS entry: %s", part)
        _exempt_cache = (raw, networks)
    return _exempt_cache[1]


def _exempt(client_ip: str) -> bool:
    networks = _exempt_networks()
    if not networks:
        return False
    try:
        address = ipaddress.ip_address(client_ip)
    except ValueError:
        return False
    return any(address in network for network in networks)


def _untrusted_proxy(scope, client_ip: str) -> bool:
    """A private-address peer sending X-Forwarded-For that Uvicorn ignored."""

    headers = dict(scope.get("headers") or [])
    forwarded = headers.get(b"x-forwarded-for")
    if not forwarded:
        return False

    # When Uvicorn trusts the proxy it replaces the client address with one
    # taken from X-Forwarded-For, so the address then appears in the header.
    forwarded_ips = {part.strip() for part in forwarded.decode("latin-1").split(",")}
    if client_ip in forwarded_ips:
        return False

    try:
        return ipaddress.ip_address(client_ip).is_private
    except ValueError:
        return False


class RateLimitMiddleware:
    """ASGI middleware applying the limits above."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)

        settings = get_settings()
        client_ip = (scope.get("client") or ("", 0))[0]
        if not client_ip or _exempt(client_ip):
            return await self.app(scope, receive, send)

        buckets = _buckets_for(scope.get("method", "GET"), scope.get("path", ""), client_ip)
        if not buckets:
            return await self.app(scope, receive, send)

        if _untrusted_proxy(scope, client_ip):
            global _warned_untrusted_proxy
            if not _warned_untrusted_proxy:
                _warned_untrusted_proxy = True
                logger.warning(
                    "Rate limiting is off for requests from %s: it sends X-Forwarded-For "
                    "but isn't in FORWARDED_ALLOW_IPS, so all its users would share one "
                    "limit. Add your reverse proxy's address or subnet to FORWARDED_ALLOW_IPS.",
                    client_ip,
                )
            return await self.app(scope, receive, send)

        for bucket, subject in buckets:
            setting, window = _BUCKETS[bucket]
            limit = int(getattr(settings, setting, 0) or 0)
            if limit <= 0:
                continue

            window_index = int(time.time()) // window
            count = await _hit(f"ratelimit:{bucket}:{subject}:{window_index}", window)

            if count > limit:
                retry_after = window - int(time.time()) % window
                logger.info(
                    "Rate limited %s (%s%s: %d/%d)",
                    client_ip,
                    bucket,
                    f" {subject[:8]}" if bucket == "config" else "",
                    count,
                    limit,
                )
                return await _too_many(send, retry_after, bucket)

        return await self.app(scope, receive, send)


async def _too_many(send, retry_after: int, bucket: str) -> None:
    message = (
        "Too many addon configs created from this address; try again later."
        if bucket == "generate"
        else "Too many requests; slow down and try again shortly."
    )
    body = json.dumps({"detail": message}).encode()

    await send({
        "type": "http.response.start",
        "status": 429,
        "headers": [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode()),
            (b"retry-after", str(max(1, retry_after)).encode()),
        ],
    })
    await send({"type": "http.response.body", "body": body})
