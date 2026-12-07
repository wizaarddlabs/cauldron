"""
Localized titles from Wikidata, looked up by IMDb ID.

Italian releases are usually named in Italian ("Il.Signore.degli.Anelli"),
which neither Cinemeta's title nor its aliases cover. Wikidata maps IMDb IDs
(property P345) to items whose Italian label is the Italian title. It needs
no API key; answers are cached for weeks.
"""

from __future__ import annotations

import logging
import re

from app.cache.store import cache_get, cache_set
from app.http_client import http_session

logger = logging.getLogger(__name__)

WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"

# Wikimedia asks automated clients to identify themselves.
_HEADERS = {
    "User-Agent": "Cauldron/1.2 (https://github.com/wizaarddlabs/cauldron)",
    "Accept": "application/sparql-results+json",
}

_IMDB_ID = re.compile(r"^tt\d{5,10}$")
_LANGUAGE = re.compile(r"^[a-z]{2,3}$")

_FOUND_TTL = 30 * 24 * 3600
_MISSING_TTL = 24 * 3600


async def localized_title(imdb_id: str | None, language: str) -> str | None:
    """The title's label in ``language`` (e.g. "it"), or None."""

    imdb_id = str(imdb_id or "").strip()
    if not _IMDB_ID.match(imdb_id) or not _LANGUAGE.match(language):
        return None

    key = f"wikidata:{language}:{imdb_id}"
    try:
        cached = await cache_get(key)
    except Exception:
        cached = None
    if cached is not None:
        return cached or None

    query = (
        "SELECT ?label WHERE { "
        f'?item wdt:P345 "{imdb_id}"; rdfs:label ?label. '
        f'FILTER(LANG(?label) = "{language}") }} LIMIT 1'
    )

    try:
        async with http_session(timeout=6, headers=_HEADERS) as client:
            response = await client.get(WIKIDATA_SPARQL, params={"query": query, "format": "json"})
            response.raise_for_status()
            bindings = response.json().get("results", {}).get("bindings", [])
    except Exception as exc:
        # Not cached: a Wikidata hiccup shouldn't hide the title for a day.
        logger.warning("Wikidata title lookup failed for %s: %s", imdb_id, exc)
        return None

    title = ""
    if bindings:
        title = str(bindings[0].get("label", {}).get("value") or "").strip()

    try:
        await cache_set(key, title, _FOUND_TTL if title else _MISSING_TTL)
    except Exception as exc:
        logger.debug("Could not cache localized title for %s: %s", imdb_id, exc)

    if title:
        logger.info("Localized title (%s) for %s: %s", language, imdb_id, title)
    return title or None
