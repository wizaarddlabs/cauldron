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
MAX_COOLDOWN = 60 * 60            # cap once repeated refusals double the pause
COOLDOWN_UNREACHABLE = 5 * 60     # site down: timeouts or Cloudflare 52x
UNREACHABLE_STRIKES = 2           # failures in a row before pausing a site that's down

# Least time between two requests to a source, shared by every search. A site
# that rate-limits per IP sees one client however many users search at once.
MIN_INTERVAL = {
    "tpb": 5.0,
}

_paused_until: dict[str, float] = {}
_strikes: dict[str, int] = {}     # refusals in a row, reset by a success
_last_request: dict[str, float] = {}
_unreachable: dict[str, int] = {}  # timeouts / 52x in a row, reset by an answer

# Cloudflare's "origin unreachable" family: the site itself is down.
_ORIGIN_DOWN = {520, 521, 522, 523, 524}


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


def reserve(source: str) -> bool:
    """Claim a request slot for ``source``; False if one was used too recently."""

    interval = MIN_INTERVAL.get(source)
    if not interval:
        return True

    now = time.monotonic()
    last = _last_request.get(source)
    if last is not None and now - last < interval:
        return False

    _last_request[source] = now
    return True


def _retry_after(value: str | None) -> float | None:
    try:
        seconds = float(value) if value is not None else None
    except ValueError:
        return None  # HTTP-date form: use the default
    if seconds is None or seconds <= 0:
        return None
    return min(seconds, MAX_RETRY_AFTER)


def record_response(source: str, status_code: int, retry_after: str | None = None) -> None:
    """Note a response from ``source``; pauses it on 403 / 429 / 52x."""

    if status_code in _ORIGIN_DOWN:
        record_unreachable(source, f"HTTP {status_code}")
        return

    _unreachable.pop(source, None)

    if status_code < 400:
        _strikes.pop(source, None)
        return

    if status_code == 403:
        base = COOLDOWN_FORBIDDEN
    elif status_code == 429:
        base = COOLDOWN_RATE_LIMITED
    else:
        return

    already_paused = not is_available(source)

    # A source that refuses again as soon as it's back gets twice the pause,
    # up to an hour, until it answers normally.
    if not already_paused:
        _strikes[source] = _strikes.get(source, 0) + 1
    strikes = _strikes.get(source, 1)
    pause = min(base * 2 ** (strikes - 1), MAX_COOLDOWN)

    if status_code == 429:
        pause = _retry_after(retry_after) or pause
    _paused_until[source] = time.monotonic() + pause

    if not already_paused:
        logger.warning(
            "Pausing source %s for %d min after HTTP %d",
            source,
            round(pause / 60) or 1,
            status_code,
        )


def record_unreachable(source: str, reason: str) -> None:
    """
    Note that ``source`` didn't answer (timeout, connection failure or a
    Cloudflare 52x). A site that fails twice in a row is paused for a few
    minutes, so searches stop waiting on a site that is down.
    """

    count = _unreachable.get(source, 0) + 1
    _unreachable[source] = count
    if count < UNREACHABLE_STRIKES or not is_available(source):
        return

    _unreachable.pop(source, None)
    _paused_until[source] = time.monotonic() + COOLDOWN_UNREACHABLE
    logger.warning(
        "Pausing source %s for %d min: not answering (%s)",
        source,
        COOLDOWN_UNREACHABLE // 60,
        reason,
    )


def reset() -> None:
    """Clear every cooldown (tests)."""
    _unreachable.clear()
    _paused_until.clear()
    _strikes.clear()
    _last_request.clear()
