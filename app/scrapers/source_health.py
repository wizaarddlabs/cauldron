"""
Back off from public torrent sites that refuse requests.

A site answering 403 (usually Cloudflare blocking the server) or 429 (rate
limited) is paused for a while instead of being hit again on every search:
that keeps searches fast and avoids getting the server's IP banned for
longer. While a source is cooling down its requests fail at once with
:class:`SourceCoolingDown`, without touching the network.

State is per process and resets on restart.
"""

from __future__ import annotations

import logging
import time

logger = logging.getLogger(__name__)

# Seconds to pause a source after each kind of refusal.
COOLDOWN_FORBIDDEN = 15 * 60      # 403: blocked; unlikely to clear quickly
COOLDOWN_RATE_LIMITED = 5 * 60    # 429 without a usable Retry-After
MAX_RETRY_AFTER = 15 * 60         # cap on a site's own Retry-After

_paused_until: dict[str, float] = {}


class SourceCoolingDown(RuntimeError):
    """Raised for a request to a source that is cooling down."""


def seconds_left(source: str) -> float:
    """Remaining cooldown for ``source``, 0 if it's available."""

    until = _paused_until.get(source)
    if until is None:
        return 0.0

    left = until - time.monotonic()
    if left <= 0:
        _paused_until.pop(source, None)
        logger.info("Source %s is back after its cooldown", source)
        return 0.0

    return left


def is_available(source: str) -> bool:
    return seconds_left(source) == 0


def _retry_after(value: str | None) -> float | None:
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None  # HTTP-date form: use the default
    if seconds is None or seconds <= 0:
        return None
    return min(seconds, MAX_RETRY_AFTER)


def record_response(source: str, status_code: int, retry_after: str | None = None) -> None:
    """Note a response from ``source``; pauses it on 403 / 429."""

    if status_code == 403:
        pause = COOLDOWN_FORBIDDEN
    elif status_code == 429:
        pause = _retry_after(retry_after) or COOLDOWN_RATE_LIMITED
    else:
        return

    already_paused = not is_available(source)
    _paused_until[source] = time.monotonic() + pause

    if not already_paused:
        logger.warning(
            "Pausing source %s for %d min after HTTP %d",
            source,
            round(pause / 60) or 1,
            status_code,
        )


def reset() -> None:
    """Clear every cooldown (tests)."""
    _paused_until.clear()
