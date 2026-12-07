"""Knaben (JSON API): a meta-index of many public trackers."""

import logging

from app import anime
from app.http_client import http_session
from app.models import TorrentResult
from app.scrapers.prowlarr import hash_from_magnet
from app.scrapers.public.common import extract_quality

logger = logging.getLogger(__name__)

KNABEN_API = "https://api.knaben.org/v1"  # no trailing slash: that 404s

_TV = 2000000
_MOVIES = 3000000
_ANIME = 6000000
# Anime sub-categories that aren't video (music, pictures, ...).
_SKIP_CATEGORIES = {6005000, 6006000, 6007000}


def _categories(media_type: str | None) -> list[int]:
    if media_type == "movie":
        return [_MOVIES]
    if media_type == "series":
        return [_TV]
    if media_type == anime.ANIME:
        return [_ANIME, _TV]
    return [_MOVIES, _TV]


def parse_knaben_hits(hits: list) -> list[TorrentResult]:
    results: list[TorrentResult] = []
    for hit in hits or []:
        if not isinstance(hit, dict):
            continue
        try:
            categories = hit.get("categoryId") or []
            if not isinstance(categories, list):
                categories = [categories]
            if any(int(c) in _SKIP_CATEGORIES for c in categories if str(c).isdigit()):
                continue

            title = str(hit.get("title") or "").strip()
            magnet = hit.get("magnetUrl") or None
            info_hash = str(hit.get("hash") or "").lower() or hash_from_magnet(magnet)
            if not title or not info_hash or len(info_hash) != 40:
                continue
            if not magnet:
                magnet = f"magnet:?xt=urn:btih:{info_hash}"

            tracker = str(hit.get("tracker") or "").strip()
            results.append(
                TorrentResult(
                    title=title,
                    info_hash=info_hash,
                    magnet=magnet,
                    size_bytes=int(hit["bytes"]) if hit.get("bytes") else None,
                    seeders=int(hit.get("seeders") or 0),
                    leechers=int(hit.get("peers") or 0),
                    source="knaben",
                    indexer=f"knaben/{tracker}" if tracker else "knaben",
                    quality=extract_quality(title),
                )
            )
        except (TypeError, ValueError):
            logger.debug("Skipping unparseable Knaben hit", exc_info=True)
    return results


class KnabenMixin:
    """Adds ``_search_knaben`` to :class:`PublicScraper`."""

    timeout: float

    async def _search_knaben(
        self,
        queries: list[str],
        media_type: str | None = None,
    ) -> list[TorrentResult]:
        results: list[TorrentResult] = []
        async with http_session(source="knaben", timeout=self.timeout) as client:
            for query in queries[:2]:
                payload = {
                    "query": query,
                    "search_type": "100%",
                    "search_field": "title",
                    "size": 150,
                    "from": 0,
                    "hide_unsafe": False,
                    "hide_xxx": True,
                    "categories": _categories(media_type),
                }
                try:
                    resp = await client.post(KNABEN_API, json=payload)
                    if resp.status_code != 200:
                        logger.debug("Knaben answered %s", resp.status_code)
                        continue
                    results.extend(parse_knaben_hits(resp.json().get("hits") or []))
                except Exception as exc:
                    logger.debug("Knaben query failed: %s", type(exc).__name__)
        return results
