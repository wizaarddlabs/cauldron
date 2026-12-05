"""
Usage figures for the admin dashboard.

Request, playback and source counters live in memory and start again at
each restart. Which configs have been used, and when last, is kept in the
config database (``config_activity``) so "active users" survives restarts.
Inline configs (carried in the addon URL) are stored only as a hash.
"""

from __future__ import annotations

import hashlib
import logging
import sqlite3
import threading
import time
from collections import Counter, defaultdict, deque
from datetime import UTC, datetime, timedelta

from app import config_store

logger = logging.getLogger(__name__)

STARTED = time.time()

# Write a config's last-seen time at most this often.
_TOUCH_INTERVAL = 15 * 60

_lock = threading.Lock()
_touched: dict[str, float] = {}

streams_by_type: Counter = Counter()
streams_by_provider: Counter = Counter()
playbacks: dict[str, Counter] = defaultdict(Counter)

# Per source: searches, failures, results, total seconds.
sources: dict[str, Counter] = defaultdict(Counter)

# Stream requests and playbacks per hour, newest last, for the last 24 hours.
_hours: deque[list] = deque(maxlen=24)


def _bucket() -> list:
    hour = int(time.time() // 3600)
    if not _hours or _hours[-1][0] != hour:
        _hours.append([hour, 0, 0])
    return _hours[-1]


def config_key(config: str) -> str:
    """A saved config's ID, or a hash of an inline (``eyJ...``) config."""

    if len(config) == 32 and all(c in "0123456789abcdef" for c in config):
        return config
    return "inline:" + hashlib.sha256(config.encode()).hexdigest()[:16]


def _connect():
    db = config_store.DB
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS config_activity (id TEXT PRIMARY KEY, last_seen TEXT)"
    )
    return conn


def record_stream(config: str, media_type: str, providers: list[str]) -> None:
    with _lock:
        streams_by_type[media_type] += 1
        for provider in providers or ["p2p"]:
            streams_by_provider[provider] += 1
        _bucket()[1] += 1

    key = config_key(config)
    now = time.time()
    if now - _touched.get(key, 0) < _TOUCH_INTERVAL:
        return
    _touched[key] = now

    try:
        with _connect() as conn:
            conn.execute(
                "INSERT INTO config_activity VALUES (?, ?) "
                "ON CONFLICT(id) DO UPDATE SET last_seen = excluded.last_seen",
                (key, datetime.now(UTC).isoformat()),
            )
    except Exception as exc:
        logger.debug("Could not record config activity: %s", exc)


def record_playback(provider: str, outcome: str) -> None:
    """outcome: resolved, cached, failed, downloading, refused (no video) or not_in_pack."""

    with _lock:
        playbacks[provider][outcome] += 1
        # Cache hits are the player asking again for a link it already has.
        if outcome == "resolved":
            _bucket()[2] += 1


def record_source(name: str, seconds: float, results: int | None) -> None:
    """One search of a source; ``results`` None for a failure or timeout."""

    with _lock:
        stats = sources[name]
        stats["searches"] += 1
        stats["milliseconds"] += int(seconds * 1000)
        if results is None:
            stats["failures"] += 1
        else:
            stats["results"] += results


def hourly() -> list[dict]:
    """The last 24 hours, oldest first, with empty hours filled in."""

    now = int(time.time() // 3600)
    known = {hour: (streams, plays) for hour, streams, plays in _hours}
    return [
        {
            "hour": datetime.fromtimestamp((now - back) * 3600, UTC).strftime("%H:00"),
            "streams": known.get(now - back, (0, 0))[0],
            "playbacks": known.get(now - back, (0, 0))[1],
        }
        for back in range(23, -1, -1)
    ]


def config_counts() -> dict:
    """Saved configs, new ones, and configs used recently."""

    now = datetime.now(UTC)
    day, week = (now - timedelta(days=1)).isoformat(), (now - timedelta(days=7)).isoformat()
    counts = {key: 0 for key in ("saved", "new_day", "new_week", "active_day", "active_week")}

    try:
        config_store.init_db()
        with _connect() as conn:
            counts["saved"], counts["new_day"], counts["new_week"] = conn.execute(
                "SELECT COUNT(*), COALESCE(SUM(created >= ?), 0), COALESCE(SUM(created >= ?), 0) "
                "FROM configs",
                (day, week),
            ).fetchone()
            counts["active_day"], counts["active_week"] = conn.execute(
                "SELECT COALESCE(SUM(last_seen >= ?), 0), COALESCE(SUM(last_seen >= ?), 0) "
                "FROM config_activity",
                (day, week),
            ).fetchone()
    except Exception as exc:
        logger.warning("Could not count configs: %s", exc)

    return counts


def reset() -> None:
    """Clear the in-memory counters (tests)."""

    with _lock:
        streams_by_type.clear()
        streams_by_provider.clear()
        playbacks.clear()
        sources.clear()
        _hours.clear()
        _touched.clear()
