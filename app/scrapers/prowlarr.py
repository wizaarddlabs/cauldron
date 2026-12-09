"""
Prowlarr source.

Searches every indexer enabled in a Prowlarr instance (for example EXT /
ext.to, which needs Prowlarr's FlareSolverr proxy to get past Cloudflare)
through Prowlarr's search API:

    GET {PROWLARR_URL}/api/v1/search?query=...&type=search&categories=...
    X-Api-Key: {PROWLARR_API_KEY}

Each enabled torrent indexer is searched with its own request
(``indexerIds=<id>``), so one slow indexer loses only its own results
instead of making the whole search time out. An indexer that misses the
timeout or fails twice in a row is skipped for 5 minutes. If the indexer list can't
be read, one combined search is made as before.

Prowlarr does the site-specific scraping; Cauldron only needs each release's
info hash. Releases that come without one are resolved by following their
download link one hop, since Prowlarr redirects magnet-only indexers to the
magnet URI. Usenet results are ignored.

Magnets are always rebuilt from the info hash. Prowlarr's own magnet links
can carry a private tracker's passkey (YggTorrent, for example) in their
tracker URLs, and Cauldron hands magnets to P2P users and API clients.
Results from indexers Prowlarr marks as private are flagged so they are
never offered as P2P streams: without the passkey nobody could download them.

Disabled unless both PROWLARR_URL and PROWLARR_API_KEY are set.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import re
from urllib.parse import parse_qs, quote, urlparse

import httpx

from app import anime
from app.config import get_settings
from app.http_client import http_session
from app.models import TorrentResult
from app.scrapers import source_health
from app.scrapers.base import Scraper
from app.scrapers.public.common import extract_quality

logger = logging.getLogger(__name__)

# Newznab/Torznab top-level categories.
_MOVIE_CATEGORIES = [2000]
_TV_CATEGORIES = [5000]

_HEX_HASH = re.compile(r"^[0-9a-fA-F]{40}$")
_BASE32_HASH = re.compile(r"^[A-Za-z2-7]{32}$")

# At most this many hashless releases are resolved per search, a few at a time,
# so one slow indexer can't hold up the whole search.
_MAX_LINK_LOOKUPS = 15
_LINK_LOOKUP_CONCURRENCY = 5

# Public trackers for the magnets Cauldron builds for public-indexer results.
_PUBLIC_TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://exodus.desync.com:6969/announce",
    "udp://tracker.torrent.eu.org:451/announce",
)


def clean_magnet(info_hash: str, title: str | None, *, private: bool) -> str:
    """
    A magnet built from the hash alone, never from the indexer's link, so no
    tracker URL (or passkey) from Prowlarr gets through. Public results get
    public trackers; private ones none, as nothing outside the tracker can
    serve them.
    """

    magnet = f"magnet:?xt=urn:btih:{info_hash}"
    if title:
        magnet += "&dn=" + quote(title, safe="")
    if not private:
        magnet += "".join("&tr=" + quote(t, safe="") for t in _PUBLIC_TRACKERS)
    return magnet


def hash_from_magnet(magnet: str | None) -> str | None:
    """Lowercase hex BTIH from a magnet URI (hex or base32 form), if any."""

    if not magnet or not magnet.lower().startswith("magnet:"):
        return None

    for xt in parse_qs(urlparse(magnet).query).get("xt", []):
        if not xt.lower().startswith("urn:btih:"):
            continue

        value = xt[len("urn:btih:"):]

        if _HEX_HASH.match(value):
            return value.lower()

        if _BASE32_HASH.match(value):
            return base64.b32decode(value.upper()).hex()

    return None


def _error_message(response: httpx.Response) -> str:
    """Prowlarr's own reason for an error response, shortened for the log."""

    try:
        body = response.json()
    except Exception:
        body = None

    message = ""
    if isinstance(body, dict):
        message = str(body.get("message") or body.get("description") or "")
    elif isinstance(body, list):
        message = "; ".join(
            str(item.get("errorMessage") or item.get("message") or "")
            for item in body
            if isinstance(item, dict)
        )
    if not message and body is None:
        message = response.text
    message = " ".join(message.split())
    return message[:200] + ("..." if len(message) > 200 else "")


class ProwlarrScraper(Scraper):
    """Search all (or selected) indexers configured in Prowlarr."""

    name = "prowlarr"

    def __init__(self) -> None:
        settings = get_settings()
        self.base_url = (settings.prowlarr_url or "").rstrip("/")
        self.api_key = settings.prowlarr_api_key or ""
        self.timeout = settings.prowlarr_timeout_seconds
        self.max_results = settings.max_results_per_scraper
        self.indexer_ids = [
            part.strip()
            for part in (settings.prowlarr_indexer_ids or "").split(",")
            if part.strip().isdigit()
        ]

    @property
    def enabled(self) -> bool:
        return bool(self.base_url and self.api_key)

    def _queries(
        self,
        query: str,
        season: str | None,
        episode: str | None,
        media_type: str | None,
    ) -> list[str]:
        if media_type == anime.ANIME:
            return anime.queries(query, int(episode) if episode is not None else None)

        if media_type == "series" and season is not None and episode is not None:
            try:
                s, e = int(season), int(episode)
            except ValueError:
                return [query]
            # The episode itself, plus season packs.
            return [f"{query} S{s:02d}E{e:02d}", f"{query} S{s:02d}"]

        return [query]

    async def search(
        self,
        query: str,
        *,
        imdb_id: str | None = None,
        season: str | None = None,
        episode: str | None = None,
        media_type: str | None = None,
    ) -> list[TorrentResult]:
        if not self.enabled:
            return []

        categories = (
            _TV_CATEGORIES if media_type == "series"
            else _MOVIE_CATEGORIES if media_type == "movie"
            else []
        )

        # Everything, link lookups included, must finish inside the
        # aggregator's limit for this source, or all results are lost.
        loop = asyncio.get_running_loop()
        deadline = loop.time() + max(1.0, get_settings().scrape_timeout_seconds - 2)

        async with http_session(
            timeout=self.timeout,
            headers={"X-Api-Key": self.api_key, "Accept": "application/json"},
        ) as client:
            indexers = await self._indexers(client)
            private_ids = {
                indexer["id"]
                for indexer in indexers
                if str(indexer.get("privacy", "")).lower() in ("private", "semiprivate")
            }
            searchable = self._searchable(indexers)
            slow: set[str] = set()
            failed: dict[str, str] = {}

            async def run(search_query: str, indexer: dict | None) -> list[dict]:
                params: list[tuple[str, str]] = [
                    ("query", search_query),
                    ("type", "search"),
                    ("limit", str(self.max_results)),
                ]
                params += [("categories", str(c)) for c in categories]
                if indexer is not None:
                    params.append(("indexerIds", str(indexer["id"])))
                else:
                    params += [("indexerIds", i) for i in self.indexer_ids]

                health_key = f"prowlarr {indexer['name']}" if indexer is not None else None
                try:
                    response = await client.get(
                        f"{self.base_url}/api/v1/search",
                        params=params,
                    )
                    response.raise_for_status()
                    data = response.json()
                except httpx.TimeoutException:
                    if indexer is None:
                        logger.warning(
                            "Prowlarr search timed out after %ss for %r: one of its indexers is "
                            "slow; limit PROWLARR_INDEXER_IDS to faster ones",
                            self.timeout,
                            search_query,
                        )
                    else:
                        slow.add(indexer["name"])
                        source_health.record_unreachable(health_key, "timeout")
                    return []
                except httpx.HTTPStatusError as exc:
                    reason = f"HTTP {exc.response.status_code}"
                    message = _error_message(exc.response)
                    if message:
                        reason += f": {message}"
                    if indexer is None:
                        logger.warning("Prowlarr search failed for %r: %s", search_query, reason)
                    else:
                        # Searched alone, an indexer that fails in Prowlarr
                        # (blocked, broken, rate-limited) gets a 400.
                        failed[indexer["name"]] = reason
                        source_health.record_unreachable(health_key, reason)
                    return []
                except Exception as exc:
                    logger.warning(
                        "Prowlarr search failed for %r%s: %s",
                        search_query,
                        f" on {indexer['name']}" if indexer is not None else "",
                        str(exc) or type(exc).__name__,
                    )
                    return []

                if health_key is not None:
                    source_health.record_response(health_key, response.status_code)
                return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []

            queries = self._queries(query, season, episode, media_type)
            if indexers:
                # One request per indexer, so a slow indexer only loses its own
                # results instead of making Prowlarr's combined search time out.
                jobs = [run(q, indexer) for q in queries for indexer in searchable]
            else:
                jobs = [run(q, None) for q in queries]
            batches = await asyncio.gather(*jobs)
            releases = [release for batch in batches for release in batch]

            if slow:
                logger.warning(
                    "Prowlarr indexer(s) didn't answer within %ss for %r: %s. "
                    "Cauldron skips an indexer for 5 min after 2 misses in a row; "
                    "disable it in Prowlarr if it keeps happening",
                    self.timeout,
                    query,
                    ", ".join(sorted(slow)),
                )

            if failed:
                logger.warning(
                    "Prowlarr indexer(s) failed for %r: %s. Cauldron skips an indexer for "
                    "5 min after 2 failures in a row; check it in Prowlarr (Indexers > Test)",
                    query,
                    "; ".join(f"{name} ({reason})" for name, reason in sorted(failed.items())),
                )

            results = await self._to_results(client, releases, private_ids, deadline)

        logger.info("Prowlarr: %d releases -> %d torrents", len(releases), len(results))
        return results

    def _searchable(self, indexers: list[dict]) -> list[dict]:
        """Enabled torrent indexers to search one by one, minus paused ones."""

        wanted = {int(i) for i in self.indexer_ids}
        chosen = []
        for indexer in indexers:
            if not indexer.get("enable", True):
                continue
            if str(indexer.get("protocol", "torrent")).lower() != "torrent":
                continue
            if wanted and indexer["id"] not in wanted:
                continue
            if not source_health.is_available(f"prowlarr {indexer['name']}"):
                continue
            chosen.append(indexer)
        return chosen

    async def _indexers(self, client) -> list[dict]:
        """Prowlarr's indexers (id, name, privacy, ...); empty if unavailable."""

        try:
            response = await client.get(f"{self.base_url}/api/v1/indexer")
            response.raise_for_status()
            indexers = response.json()
        except Exception as exc:
            logger.warning("Prowlarr indexer list failed: %s", exc)
            return []

        if not isinstance(indexers, list):
            return []

        return [
            {**indexer, "name": str(indexer.get("name") or indexer["id"])}
            for indexer in indexers
            if isinstance(indexer, dict) and isinstance(indexer.get("id"), int)
        ]

    async def _to_results(
        self,
        client,
        releases: list[dict],
        private_ids: set[int] | None = None,
        deadline: float | None = None,
    ) -> list[TorrentResult]:
        private_ids = private_ids or set()
        results: list[TorrentResult] = []
        unresolved: list[dict] = []

        for release in releases:
            if str(release.get("protocol", "torrent")).lower() != "torrent":
                continue

            info_hash = self._hash_of(release)

            if info_hash:
                results.append(self._result(release, info_hash, private_ids))
            elif release.get("downloadUrl") or release.get("magnetUrl"):
                unresolved.append(release)

        if unresolved:
            semaphore = asyncio.Semaphore(_LINK_LOOKUP_CONCURRENCY)

            async def resolve(release: dict) -> TorrentResult | None:
                async with semaphore:
                    info_hash = await self._hash_from_link(client, release)
                return self._result(release, info_hash, private_ids) if info_hash else None

            # Some indexers (LimeTorrents) only give the magnet on a details
            # page, which Prowlarr fetches a couple of seconds apart: keep
            # what resolves before the deadline, drop the rest.
            tasks = [
                asyncio.ensure_future(resolve(r)) for r in unresolved[:_MAX_LINK_LOOKUPS]
            ]
            remaining = None
            if deadline is not None:
                remaining = max(0.0, deadline - asyncio.get_running_loop().time())
            done, pending = await asyncio.wait(tasks, timeout=remaining)

            for task in pending:
                task.cancel()

            resolved = [
                task.result()
                for task in done
                if not task.cancelled() and task.exception() is None
            ]
            results.extend(r for r in resolved if r)

            if pending:
                logger.info(
                    "Prowlarr: %d download-link lookups cut off at the time limit",
                    len(pending),
                )

            skipped = len(unresolved) - sum(1 for r in resolved if r)
            if skipped:
                logger.debug("Prowlarr: %d releases without a usable info hash", skipped)

        return results

    @staticmethod
    def _hash_of(release: dict) -> str | None:
        info_hash = str(release.get("infoHash") or "").strip()

        if _HEX_HASH.match(info_hash):
            return info_hash.lower()

        return hash_from_magnet(release.get("magnetUrl")) or hash_from_magnet(
            release.get("guid")
        )

    async def _hash_from_link(self, client, release: dict) -> str | None:
        """
        Follow a Prowlarr download link one hop: for magnet-only indexers
        Prowlarr answers with a redirect to the magnet URI.
        """

        url = release.get("magnetUrl") or release.get("downloadUrl")

        if not url or not str(url).lower().startswith("http"):
            return None

        try:
            response = await client.get(url, follow_redirects=False)
        except Exception as exc:
            logger.debug("Prowlarr link lookup failed: %s", exc)
            return None

        if response.is_redirect:
            return hash_from_magnet(response.headers.get("location"))

        return None

    @staticmethod
    def _result(release: dict, info_hash: str, private_ids: set[int] | None = None) -> TorrentResult:
        title = str(release.get("title") or "")

        def as_int(value):
            try:
                return int(value) if value is not None else None
            except (TypeError, ValueError):
                return None

        private = release.get("indexerId") in (private_ids or set())

        return TorrentResult(
            title=title,
            info_hash=info_hash,
            magnet=clean_magnet(info_hash, title, private=private),
            private=private,
            size_bytes=as_int(release.get("size")),
            seeders=as_int(release.get("seeders")),
            leechers=as_int(release.get("leechers")),
            source="prowlarr",
            indexer=str(release.get("indexer") or "Prowlarr"),
            quality=extract_quality(title),
        )
