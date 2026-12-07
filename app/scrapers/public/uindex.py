"""UIndex (HTML scraping): a general public index with good coverage."""

import logging
from urllib.parse import quote

from bs4 import BeautifulSoup

from app import anime
from app.http_client import http_session
from app.models import TorrentResult
from app.scrapers.prowlarr import hash_from_magnet
from app.scrapers.public.common import extract_quality, parse_size

logger = logging.getLogger(__name__)

UINDEX_BASE = "https://uindex.org"


def _category(media_type: str | None) -> int:
    if media_type == "movie":
        return 1
    if media_type == "series":
        return 2
    if media_type == anime.ANIME:
        return 7
    return 0


def _int(text: str) -> int:
    digits = "".join(ch for ch in text if ch.isdigit())
    return int(digits) if digits else 0


def parse_uindex_html(html: str) -> list[TorrentResult]:
    results: list[TorrentResult] = []
    soup = BeautifulSoup(html, "html.parser")

    for row in soup.find_all("tr"):
        magnet_link = row.find("a", href=lambda h: bool(h) and h.startswith("magnet:?xt=urn:btih:"))
        cells = row.find_all("td", recursive=False) or row.find_all("td")
        if magnet_link is None or len(cells) < 3:
            continue

        try:
            magnet = magnet_link["href"]
            info_hash = hash_from_magnet(magnet)
            if not info_hash:
                continue

            title_cell = cells[1]
            anchor = title_cell.find("a", href=lambda h: bool(h) and h.startswith("/details.php"))
            if anchor is None:
                anchors = [a for a in title_cell.find_all("a") if a.get_text(strip=True)]
                anchor = anchors[1] if len(anchors) >= 2 else (anchors[0] if anchors else None)
            title = anchor.get_text(strip=True) if anchor is not None else ""
            if not title:
                continue

            results.append(
                TorrentResult(
                    title=title,
                    info_hash=info_hash,
                    magnet=magnet,
                    size_bytes=parse_size(cells[2].get_text(" ", strip=True)),
                    seeders=_int(cells[4].get_text()) if len(cells) > 4 else 0,
                    leechers=_int(cells[5].get_text()) if len(cells) > 5 else 0,
                    source="uindex",
                    indexer="uindex",
                    quality=extract_quality(title),
                )
            )
        except Exception:
            logger.debug("Skipping unparseable UIndex row", exc_info=True)

    return results


class UIndexMixin:
    """Adds ``_search_uindex`` to :class:`PublicScraper`."""

    timeout: float

    async def _search_uindex(
        self,
        queries: list[str],
        media_type: str | None = None,
    ) -> list[TorrentResult]:
        results: list[TorrentResult] = []
        async with http_session(
            source="uindex",
            timeout=self.timeout,
            headers={"User-Agent": "Mozilla/5.0"},
            follow_redirects=True,
        ) as client:
            for query in queries[:2]:
                url = f"{UINDEX_BASE}/search.php?search={quote(query)}&c={_category(media_type)}"
                try:
                    resp = await client.get(url)
                    if resp.status_code != 200:
                        logger.debug("UIndex answered %s", resp.status_code)
                        continue
                    results.extend(parse_uindex_html(resp.text))
                except Exception as exc:
                    logger.debug("UIndex query failed: %s", type(exc).__name__)
        return results
