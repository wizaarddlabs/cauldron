"""
Public torrent site scrapers - no external services required.

Sources (one module each under app/scrapers/public/):

- Zilean (optional, self-hosted DMM hash lists)
- Bitsearch (API)
- The Pirate Bay (via apibay.org API)
- 1337x (web scraping)
- YTS (API)
- Nyaa (web scraping) - Anime-focused
- EZTV (API) - TV-focused
- Knaben (API) - meta-index of many public trackers
- UIndex (web scraping)
- IlCorsaroNero (web scraping) - Italian, only for Italian-language users
"""

import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

from app import anime
from app.config import get_settings
from app.models import TorrentResult
from app.scrapers import source_health
from app.scrapers.base import Scraper
from app.scrapers.public.bitsearch import BitsearchMixin
from app.scrapers.public.common import extract_quality, parse_size
from app.scrapers.public.eztv import EztvMixin
from app.scrapers.public.ilcorsaronero import IlCorsaroNeroMixin
from app.scrapers.public.knaben import KnabenMixin
from app.scrapers.public.nyaa import NyaaMixin
from app.scrapers.public.tpb import PirateBayMixin
from app.scrapers.public.uindex import UIndexMixin
from app.scrapers.public.x1337 import X1337Mixin
from app.scrapers.public.yts import YtsMixin
from app.scrapers.public.zilean import ZileanMixin

logger = logging.getLogger(__name__)

settings = get_settings()

# Backwards-compatible aliases for the helpers that used to live here.
_extract_quality = extract_quality


class PublicScraper(
    ZileanMixin,
    BitsearchMixin,
    PirateBayMixin,
    X1337Mixin,
    YtsMixin,
    NyaaMixin,
    EztvMixin,
    KnabenMixin,
    UIndexMixin,
    IlCorsaroNeroMixin,
    Scraper,
):
    """
    Aggregates results from multiple public torrent sources.
    Falls back between sources if one fails.
    """

    name = "public"

    def __init__(self):
        # Leave time for merging before the aggregator's own limit.
        self._source_timeout = max(1.0, settings.scrape_timeout_seconds - 3)
        # Per request: a site makes a few requests in a row, so one hung
        # request must not use up the site's whole time limit.
        self.timeout = max(1.0, self._source_timeout / 3)
        self._bitsearch_cache: dict[
            str,
            tuple[float, list[TorrentResult]]
        ] = {}

    async def search(
        self,
        query: str,
        *,
        imdb_id: str | None = None,
        season: str | None = None,
        episode: str | None = None,
        media_type: str | None = None,
    ) -> list[TorrentResult]:
        """
        Search across all public sources and merge results.
        """

        results_lists = await asyncio.gather(
            *(
                search
                for _, search in self.site_searches(
                    query,
                    imdb_id=imdb_id,
                    season=season,
                    episode=episode,
                    media_type=media_type,
                )
            ),
            return_exceptions=True,
        )

        seen_hashes = set()
        unique_results = []

        for results in results_lists:
            if not isinstance(results, list):
                continue
            for result in results:
                if result.info_hash not in seen_hashes:
                    seen_hashes.add(result.info_hash)
                    unique_results.append(result)

        unique_results.sort(
            key=lambda r: r.seeders or 0,
            reverse=True,
        )

        return unique_results

    def site_searches(
        self,
        query: str,
        *,
        imdb_id: str | None = None,
        season: str | None = None,
        episode: str | None = None,
        media_type: str | None = None,
    ) -> list[tuple[str, Coroutine[Any, Any, list[TorrentResult]]]]:
        """
        One (name, search) per public site to run for this request, each
        under its own time limit. The aggregator runs them as separate
        sources, so a slow site never holds back the fast ones.
        """

        queries = self._build_queries(
            query,
            season,
            episode,
            media_type,
        )

        # (source name, enabled, search factory). Sources are started only
        # when enabled and not cooling down after a 403 / 429.
        sources = [
            ("tpb", settings.tpb_enabled, lambda: self._search_tpb(queries, imdb_id)),
            ("1337x", settings.x1337_enabled, lambda: self._search_1337x(queries)),
            # Anime-only site that rate-limits quickly: one query is enough.
            ("nyaa", settings.nyaa_enabled, lambda: self._search_nyaa(queries[:1])),
            ("bitsearch", settings.bitsearch_enabled, lambda: self._search_bitsearch(queries[0])),
            (
                "zilean",
                # Zilean looks titles up by IMDb ID only.
                settings.zilean_enabled and str(imdb_id or "").startswith("tt"),
                lambda: self._search_zilean(imdb_id, season, episode),
            ),
            (
                "yts",
                settings.yts_enabled and media_type == "movie",
                lambda: self._search_yts(queries, imdb_id),
            ),
            (
                "eztv",
                settings.eztv_enabled and media_type == "series",
                lambda: self._search_eztv(queries, imdb_id, season, episode),
            ),
            (
                "knaben",
                settings.knaben_enabled,
                lambda: self._search_knaben(queries, media_type),
            ),
            (
                "uindex",
                settings.uindex_enabled,
                lambda: self._search_uindex(queries, media_type),
            ),
        ]
        return self._start(sources)

    def italian_searches(
        self,
        titles: list[str],
        *,
        season: str | None = None,
        episode: str | None = None,
        media_type: str | None = None,
        extra_title: str | None = None,
    ) -> list[tuple[str, Coroutine[Any, Any, list[TorrentResult]]]]:
        """
        Searches for Italian-language users: IlCorsaroNero by the Italian
        and original titles, and Knaben / UIndex by the Italian title when
        it differs from the one the shared search already used.
        """

        queries: list[str] = []
        for title in titles:
            queries.extend(self._build_queries(title, season, episode, media_type)[:2])
        queries = list(dict.fromkeys(queries))

        # The Italian title alone often finds season packs and Italian
        # releases named without an episode tag.
        corsaro_queries = list(dict.fromkeys([*titles, *queries]))

        sources = [
            (
                "ilcorsaronero",
                settings.ilcorsaronero_enabled,
                lambda: self._search_ilcorsaronero(corsaro_queries, media_type, season, episode),
            ),
        ]
        if extra_title:
            extra = self._build_queries(extra_title, season, episode, media_type)
            sources += [
                ("knaben", settings.knaben_enabled, lambda: self._search_knaben(extra, media_type)),
                ("uindex", settings.uindex_enabled, lambda: self._search_uindex(extra, media_type)),
            ]
        return self._start(sources)

    def _start(self, sources) -> list[tuple[str, Coroutine[Any, Any, list[TorrentResult]]]]:
        searches = []
        for name, enabled, start in sources:
            if not enabled:
                continue
            if not source_health.is_available(name):
                logger.debug(
                    "Skipping %s: cooling down for %.0fs more",
                    name,
                    source_health.seconds_left(name),
                )
                continue
            searches.append((name, self._limited(name, start())))

        return searches

    async def _limited(self, name: str, search) -> list[TorrentResult]:
        """
        One source's search with its own time limit, a little under the
        aggregator's limit for the whole public scraper: a slow site is
        dropped on its own instead of taking every other site's results
        down with it.
        """

        try:
            return await asyncio.wait_for(search, timeout=self._source_timeout)
        except TimeoutError:
            logger.warning("Public source %s timed out after %.0fs", name, self._source_timeout)
            return []
        except source_health.SourceCoolingDown:
            return []

    def _build_queries(
        self,
        query: str,
        season: str | None = None,
        episode: str | None = None,
        media_type: str | None = None,
    ) -> list[str]:
        """Build multiple query variations for better results."""

        if media_type == anime.ANIME:
            return anime.queries(query, int(episode) if episode is not None else None)

        queries = [query]

        if media_type == "series" and season is not None and episode is not None:
            try:
                s = int(season)
                e = int(episode)

                queries.extend([
                    f"{query} S{s:02d}E{e:02d}",
                    f"{query} Season {s} Episode {e}",
                    f"{query} {s}x{e}",
                ])

            except ValueError:
                pass

        return list(dict.fromkeys(queries))

    @staticmethod
    def _parse_size(
        size_str: str,
    ) -> int | None:
        """Convert a human-readable torrent size to bytes."""
        return parse_size(size_str)
