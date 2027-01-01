"""Resolve Stremio IDs to title/year/aliases via Cinemeta (IMDb as a fallback)."""

import logging

from fastapi import HTTPException

from app.cache.store import cache_get, cache_set
from app.http_client import http_session

logger = logging.getLogger(__name__)

CINEMETA_URL = (
    "https://v3-cinemeta.strem.io/meta/{type}/{id}.json"
)

# IMDb's own title search, used when Cinemeta doesn't have a title yet
# (shows added to IMDb in the last few days) or doesn't answer.
IMDB_SUGGEST_URL = "https://v3.sg.media-imdb.com/suggestion/t/{id}.json"

# Title details barely change: cache them so repeat requests (and every
# episode of a show) don't each ask Cinemeta, and a slow Cinemeta doesn't
# break titles people are already watching.
_META_TTL = 6 * 3600

def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def episode_exists(videos, season, episode) -> bool:
    """
    False only for an episode number no season of the show comes close to
    (S3E229 of an eight-episode-a-season show), as sent by clients that step
    through episode numbers.

    Season numbers are not compared: catalogs built from TMDB or TVDB number
    seasons differently from Cinemeta, so a season Cinemeta lacks, or one it
    splits or merges, can still be real. The limit is twice the longest
    season Cinemeta lists, and at least ten episodes past it. Anything
    Cinemeta does not cover counts as existing.
    """

    if not season or episode is None or not isinstance(videos, list):
        return True

    longest = 0
    for video in videos:
        if not isinstance(video, dict):
            continue
        ep = _int(video.get("episode", video.get("number")))
        if ep is not None and _int(video.get("season")):
            longest = max(longest, ep)

    if not longest:
        return True
    return episode <= max(longest * 2, longest + 10)

# =========================================================
# MEDIA RESOLUTION
# =========================================================


async def _cinemeta_meta(kind: str, imdb_id: str) -> dict:
    """Cinemeta's ``meta`` for a title, cached for a few hours."""

    key = f"cinemeta:{kind}:{imdb_id}"
    try:
        cached = await cache_get(key)
    except Exception:
        cached = None
    if isinstance(cached, dict) and cached:
        return cached

    url = CINEMETA_URL.format(type=kind, id=imdb_id)
    try:
        # Cinemeta redirects some titles (to cinemeta-live.strem.io).
        async with http_session(timeout=10, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
            data = response.json()
    except Exception as exc:
        # One line, not a traceback: Cinemeta being slow isn't our bug.
        logger.warning("Cinemeta lookup failed for %s %s: %s", kind, imdb_id, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Unable to resolve metadata") from exc

    meta = data.get("meta") or {}
    if meta.get("name") or meta.get("title"):
        try:
            await cache_set(key, meta, _META_TTL)
        except Exception as exc:
            logger.debug("Could not cache Cinemeta meta for %s: %s", imdb_id, exc)
    return meta


async def _imdb_meta(imdb_id: str) -> dict:
    """Name and year from IMDb's title search; empty if IMDb has none."""

    key = f"imdb:{imdb_id}"
    try:
        cached = await cache_get(key)
    except Exception:
        cached = None
    if isinstance(cached, dict) and cached:
        return cached

    try:
        async with http_session(timeout=5, follow_redirects=True) as client:
            response = await client.get(IMDB_SUGGEST_URL.format(id=imdb_id))
            response.raise_for_status()
            data = response.json()
    except Exception as exc:
        logger.warning("IMDb lookup failed for %s: %s", imdb_id, type(exc).__name__)
        return {}

    entries = data.get("d") if isinstance(data, dict) else None
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("id") == imdb_id and entry.get("l"):
            meta = {"name": str(entry["l"]), "year": entry.get("y")}
            try:
                await cache_set(key, meta, _META_TTL)
            except Exception as exc:
                logger.debug("Could not cache IMDb meta for %s: %s", imdb_id, exc)
            return meta
    return {}


async def _title_meta(kind: str, imdb_id: str) -> dict:
    """Cinemeta's meta, or IMDb's name and year when Cinemeta has no title."""

    try:
        meta = await _cinemeta_meta(kind, imdb_id)
    except HTTPException:
        fallback = await _imdb_meta(imdb_id)
        if fallback:
            logger.info("Using IMDb's title for %s while Cinemeta is unavailable", imdb_id)
            return fallback
        raise

    if meta.get("name") or meta.get("title"):
        return meta

    fallback = await _imdb_meta(imdb_id)
    if fallback:
        logger.info("Cinemeta has no title for %s yet; using IMDb's", imdb_id)
        return {**meta, **fallback}
    return meta


async def resolve_media(type_: str, id_: str):
    imdb_id = id_
    season = None
    episode = None

    # Some clients send a movie with an episode suffix ("tt0087056:1:1").
    # Movies have no episodes: look the film up by its IMDb ID alone.
    if type_ != "series" and ":" in id_:
        imdb_id = id_.split(":", 1)[0]

    if type_ == "series" and ":" in id_:
        parts = id_.split(":")

        imdb_id = parts[0]

        if len(parts) >= 2:
            try:
                season = int(parts[1])
            except ValueError:
                season = None

        if len(parts) >= 3:
            try:
                episode = int(parts[2])
            except ValueError:
                episode = None

    kind = "movie" if type_ == "movie" else "series"
    meta = await _title_meta(kind, imdb_id)

    title = meta.get("name") or meta.get("title")

    if not title:
        raise HTTPException(
            status_code=404,
            detail=f"Could not resolve title for {imdb_id}",
        )

    year = meta.get("year")

    try:
        year = int(year) if year else None
    except (TypeError, ValueError):
        year = None

    aliases = meta.get("aliases") or []

    exists = episode_exists(meta.get("videos"), season, episode)

    logger.info("=== RESOLVED MEDIA ===")
    logger.info("Type: %s", type_)
    logger.info("IMDb: %s", imdb_id)
    logger.info("Title: %s", title)
    logger.info("Year: %s", year)
    logger.info("Aliases: %s", aliases)
    logger.info("Season: %s", season)
    logger.info("Episode: %s", episode)
    if type_ == "movie" and meta.get("released"):
        logger.info("Released: %s", meta.get("released"))

    return {
        "type": type_,
        "imdb_id": imdb_id,
        "title": title,
        "year": year,
        "aliases": aliases,
        "season": season,
        "episode": episode,
        "exists": exists,
        # Cinemeta's release date ("2026-12-18T00:00:00.000Z"), if it has one.
        "released": meta.get("released"),
    }
