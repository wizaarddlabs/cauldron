"""EZTV API, TV-focused."""

import logging
import re

from app.config import get_settings
from app.http_client import http_session
from app.models import TorrentResult
from app.scrapers.public.common import extract_quality

logger = logging.getLogger(__name__)

settings = get_settings()

_BASE_URL = "https://eztvx.to/api/get-torrents"
_PAGE_SIZE = 100
# Newest first, 100 a page: 5 pages reach back about 500 releases, a few
# seasons of a long-running daily or weekly show.
_MAX_PAGES = 5
_HASH = re.compile(r"magnet:\?xt=urn:btih:([a-fA-F0-9]{40})")


def _imdb_number(imdb_id: str | None) -> str | None:
    """
    "tt0452046" -> "452046". EZTV's API takes the IMDb number without the
    "tt" prefix or leading zeros; given anything else it ignores the
    filter and returns its newest torrents for every show.
    """

    if not imdb_id:
        return None
    match = re.fullmatch(r"(?:tt)?0*(\d+)", imdb_id.strip())
    return match.group(1) if match else None


def _episode_key(torrent: dict) -> tuple[int, int] | None:
    """(season, episode) from EZTV's own fields; None for packs and specials."""

    try:
        season = int(torrent.get("season") or 0)
        episode = int(torrent.get("episode") or 0)
    except (TypeError, ValueError):
        return None
    return (season, episode) if season > 0 and episode > 0 else None


def _wanted_key(season: str | None, episode: str | None) -> tuple[int, int] | None:
    try:
        return (int(season), int(episode)) if season and episode else None
    except ValueError:
        return None


def _to_result(torrent: dict) -> TorrentResult | None:
    title = torrent.get("title") or ""
    magnet = torrent.get("magnet_url") or ""
    match = _HASH.search(magnet)
    if not title or not match:
        return None

    size_bytes = torrent.get("size_bytes")
    if isinstance(size_bytes, str):
        size_bytes = int(size_bytes) if size_bytes.isdigit() else None

    return TorrentResult(
        title=title,
        info_hash=match.group(1).lower(),
        magnet=magnet,
        size_bytes=size_bytes,
        seeders=torrent.get("seeds") or 0,
        leechers=torrent.get("peers") or 0,
        source="eztv",
        indexer="EZTV",
        quality=extract_quality(title),
    )


class EztvMixin:
    """Adds ``_search_eztv`` to :class:`PublicScraper`."""

    timeout: float

    async def _search_eztv(
        self,
        queries: list[str],
        imdb_id: str | None = None,
        season: str | None = None,
        episode: str | None = None,
    ) -> list[TorrentResult]:
        # EZTV can only be searched by IMDb ID: without one there is no
        # query that returns this show rather than the newest uploads.
        wanted = _imdb_number(imdb_id)
        if not wanted:
            return []

        # EZTV lists a show's torrents newest first, 100 a page. An older
        # episode of a long-running show is further back: keep paging until
        # a page reaches releases older than the requested episode.
        target = _wanted_key(season, episode)
        max_pages = _MAX_PAGES if target else 1

        results: list[TorrentResult] = []
        try:
            async with http_session(source="eztv", timeout=self.timeout) as client:
                for page in range(1, max_pages + 1):
                    resp = await client.get(
                        _BASE_URL,
                        params={"imdb_id": wanted, "limit": _PAGE_SIZE, "page": page},
                    )
                    if resp.status_code != 200:
                        break

                    data = resp.json()
                    torrents = data.get("torrents") or []
                    reached_older = False
                    for torrent in torrents:
                        # The API falls back to its newest uploads when it
                        # doesn't know the ID: keep only this show's torrents.
                        if _imdb_number(str(torrent.get("imdb_id") or "")) != wanted:
                            continue
                        key = _episode_key(torrent)
                        if target and key and key < target:
                            reached_older = True
                        try:
                            result = _to_result(torrent)
                        except Exception:
                            logger.debug("Skipping unparseable EZTV result", exc_info=True)
                            continue
                        if result:
                            results.append(result)

                    total = data.get("torrents_count")
                    if (
                        reached_older
                        or len(torrents) < _PAGE_SIZE
                        or (isinstance(total, int) and page * _PAGE_SIZE >= total)
                    ):
                        break
        except Exception:
            logger.warning("EZTV search failed", exc_info=True)

        return results
