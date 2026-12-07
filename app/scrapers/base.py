"""
Abstract interface every scraper/indexer source must implement.

Adding a new source = subclass this and implement `search`. The rest of the
app (caching, debrid resolution, Stremio formatting) works with any scraper
that returns a list[TorrentResult].
"""
from abc import ABC, abstractmethod

from app.models import TorrentResult


class Scraper(ABC):
    name: str

    @abstractmethod
    async def search(self, query: str, *, imdb_id: str | None = None, season: str | None = None, episode: str | None = None, media_type: str | None = None) -> list[TorrentResult]:
        """
        Search this source for torrents matching a free-text query
        (and/or an IMDb id, when the source supports lookups by it).
        Must return quickly-parseable results with a valid info_hash.
        """
        raise NotImplementedError


def stream_file_idx(stream: dict) -> int | None:
    """The stream's fileIdx (which file of the torrent it plays), if valid."""

    value = stream.get("fileIdx")
    if isinstance(value, bool):
        return None
    try:
        value = int(value)
    except (TypeError, ValueError):
        return None
    return value if 0 <= value < 100_000 else None
