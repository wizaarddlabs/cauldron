"""
Torrents Cauldron has found to hold no video at all: fake releases such as a
"WEB-DL" that is really a single .exe. Playback records them when it refuses
one, and stream results leave them out for everyone afterwards.

Only playback adds hashes, and only after reading the torrent's file list,
so a real release can't end up here from its name alone.
"""

import logging
import sqlite3
import threading
from datetime import UTC, datetime

from app import config_store

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_blocked: set[str] | None = None


def _connect():
    db = config_store.DB
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE IF NOT EXISTS fake_torrents ("
        "hash TEXT PRIMARY KEY, added TEXT, reason TEXT)"
    )
    return conn


def _load() -> set[str]:
    global _blocked

    with _lock:
        if _blocked is None:
            try:
                with _connect() as conn:
                    _blocked = {row[0] for row in conn.execute("SELECT hash FROM fake_torrents")}
            except Exception as exc:
                logger.warning("Fake-torrent list unavailable: %s", exc)
                return set()
        return _blocked


def add(info_hash: str, reason: str) -> None:
    """Remember a torrent with no video file, so results leave it out."""

    info_hash = str(info_hash or "").strip().lower()
    if not info_hash:
        return

    blocked = _load()

    try:
        with _lock, _connect() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO fake_torrents VALUES (?, ?, ?)",
                (info_hash, datetime.now(UTC).isoformat(), reason[:300]),
            )
    except Exception as exc:
        logger.warning("Could not record fake torrent %s: %s", info_hash, exc)

    blocked.add(info_hash)


def is_blocked(info_hash: str) -> bool:
    return str(info_hash or "").strip().lower() in _load()


def reset() -> None:
    """Forget the in-memory copy (tests point the database elsewhere)."""

    global _blocked
    with _lock:
        _blocked = None


def entries() -> list[dict]:
    """Every recorded fake, newest first, for the admin dashboard."""

    try:
        with _connect() as conn:
            rows = conn.execute(
                "SELECT hash, added, reason FROM fake_torrents ORDER BY added DESC"
            ).fetchall()
    except Exception as exc:
        logger.warning("Fake-torrent list unavailable: %s", exc)
        return []

    return [{"hash": h, "added": added, "reason": reason} for h, added, reason in rows]


def remove(info_hash: str) -> bool:
    """Unblock a torrent. True if it was on the list."""

    info_hash = str(info_hash or "").strip().lower()
    blocked = _load()

    try:
        with _lock, _connect() as conn:
            removed = conn.execute(
                "DELETE FROM fake_torrents WHERE hash = ?", (info_hash,)
            ).rowcount
    except Exception as exc:
        logger.warning("Could not unblock %s: %s", info_hash, exc)
        return False

    blocked.discard(info_hash)
    return bool(removed)
