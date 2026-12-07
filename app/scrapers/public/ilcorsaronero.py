"""
IlCorsaroNero (HTML scraping): the main Italian torrent index.

Searched only for users whose language settings include Italian (see
:func:`app.scrapers.aggregator.search_all`). Each result needs its detail
page fetched for the magnet, so only the most relevant rows are opened.
"""

import asyncio
import logging
import re
from urllib.parse import quote

from bs4 import BeautifulSoup

from app import anime
from app.http_client import http_session
from app.models import TorrentResult
from app.scrapers.prowlarr import hash_from_magnet
from app.scrapers.public.common import extract_quality, parse_size

logger = logging.getLogger(__name__)

CORSARO_BASE = "https://ilcorsaronero.link"
_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)
MAX_DETAIL_PAGES = 8

_MOVIE_CATEGORIES = {"film", "animazione - film"}
_SERIES_CATEGORIES = {"serie tv", "animazione - serie"}
_MAGNET = re.compile(r"magnet:\?xt=urn:btih:[^\"'\s<>]+", re.IGNORECASE)


def _accepted(media_type: str | None) -> set[str]:
    if media_type == "movie":
        return _MOVIE_CATEGORIES
    if media_type in ("series", anime.ANIME):
        return _SERIES_CATEGORIES
    return _MOVIE_CATEGORIES | _SERIES_CATEGORIES


def parse_corsaro_search(html: str, media_type: str | None) -> list[dict]:
    """Rows of a search page as {title, path, size_bytes, seeders, leechers}."""

    soup = BeautifulSoup(html, "html.parser")
    accepted = _accepted(media_type)
    rows = []
    for row in soup.select("tbody tr"):
        cells = row.find_all("td")
        if not cells:
            continue
        span = cells[0].find("span")
        category = (span or cells[0]).get_text(" ", strip=True).lower()
        if category not in accepted:
            continue
        anchor = row.select_one("th a")
        if anchor is None or not anchor.get("href"):
            continue
        seeds = row.select_one("td.text-green-500")
        leech = row.select_one("td.text-red-500")
        rows.append({
            "title": anchor.get_text(" ", strip=True),
            "path": anchor["href"],
            "size_bytes": parse_size(cells[3].get_text(" ", strip=True)) if len(cells) > 3 else None,
            "seeders": int(seeds.get_text(strip=True) or 0) if seeds and seeds.get_text(strip=True).isdigit() else 0,
            "leechers": int(leech.get_text(strip=True) or 0) if leech and leech.get_text(strip=True).isdigit() else 0,
        })
    return rows


def magnet_from_detail(html: str) -> str | None:
    soup = BeautifulSoup(html, "html.parser")
    link = soup.select_one('a[href^="magnet:?"]')
    if link is not None:
        return link["href"]
    match = _MAGNET.search(html)
    return match.group(0) if match else None


def _priority(title: str, season: str | None, episode: str | None) -> int:
    """Lower sorts first: the exact episode, then season packs, then the rest."""

    if season is None:
        return 0
    try:
        s = int(season)
    except ValueError:
        return 0
    upper = title.upper()
    if episode is not None:
        try:
            e = int(episode)
        except ValueError:
            e = None
        if e is not None and (
            re.search(rf"S0?{s}E0?{e}(?!\d)", upper) or re.search(rf"\b{s}X0?{e}(?!\d)", upper)
        ):
            return 0
    if re.search(rf"S0?{s}(?!\d|E)|STAGION[EI]\s*0?{s}(?!\d)|SEASON\s*0?{s}(?!\d)", upper):
        return 1
    return 2


class IlCorsaroNeroMixin:
    """Adds ``_search_ilcorsaronero`` to :class:`PublicScraper`."""

    timeout: float

    async def _search_ilcorsaronero(
        self,
        queries: list[str],
        media_type: str | None = None,
        season: str | None = None,
        episode: str | None = None,
    ) -> list[TorrentResult]:
        rows: list[dict] = []
        async with http_session(
            source="ilcorsaronero",
            timeout=self.timeout,
            headers={"User-Agent": _UA},
            follow_redirects=True,
        ) as client:
            for query in list(dict.fromkeys(queries))[:2]:
                url = f"{CORSARO_BASE}/search?q={quote(query)}"
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        logger.debug("IlCorsaroNero answered %s", resp.status_code)
                        continue
                    rows.extend(parse_corsaro_search(resp.text, media_type))
                except Exception as exc:
                    logger.debug("IlCorsaroNero search failed: %s", type(exc).__name__)

            unique = list({row["path"]: row for row in rows}.values())
            unique.sort(key=lambda r: (_priority(r["title"], season, episode), -r["seeders"]))

            async def detail(row: dict) -> TorrentResult | None:
                try:
                    path = row["path"]
                    url = path if path.startswith("http") else f"{CORSARO_BASE}{path}"
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        return None
                    magnet = magnet_from_detail(resp.text)
                    info_hash = hash_from_magnet(magnet)
                    if not info_hash:
                        return None
                    return TorrentResult(
                        title=row["title"],
                        info_hash=info_hash,
                        magnet=magnet,
                        size_bytes=row["size_bytes"],
                        seeders=row["seeders"],
                        leechers=row["leechers"],
                        source="ilcorsaronero",
                        indexer="ilcorsaronero",
                        quality=extract_quality(row["title"]),
                    )
                except Exception as exc:
                    logger.debug("IlCorsaroNero detail failed: %s", type(exc).__name__)
                    return None

            found = await asyncio.gather(*(detail(row) for row in unique[:MAX_DETAIL_PAGES]))

        return [result for result in found if result is not None]
