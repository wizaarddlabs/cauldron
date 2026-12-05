"""
Anime requests by Kitsu ID (``kitsu:7442`` for a film, ``kitsu:7442:5`` for
episode 5), as sent by Stremio anime catalogs such as Anime Kitsu.

Kitsu lists each season of a show as its own entry, numbering episodes from
1, so a Kitsu ID carries no season. Releases are named in several ways:

    [SubsPlease] Sousou no Frieren - 05 (1080p) [ABCD1234].mkv
    Frieren Beyond Journeys End S01E05 1080p WEB
    [Erai-raws] Shingeki no Kyojin Season 2 - 05 [1080p]

so titles are matched against every name Kitsu lists (English, romaji,
abbreviations), a leading [Group] tag is ignored, and the season number
comes from the entry's own title ("Season 2", "2nd Season") when it has one.
"""

import logging
import re

from fastapi import HTTPException

from app.config import get_settings
from app.filtering.episodes import title_matches_episode
from app.http_client import http_session

logger = logging.getLogger(__name__)

ANIME = "anime"

# "Season 2", "2nd Season", "S2" / "S02" at the end of an entry's title.
_TITLE_SEASON = re.compile(
    r"[\s:._-]+(?:season[\s._-]*(\d{1,2})|(\d{1,2})(?:st|nd|rd|th)[\s._-]*season|s(\d{1,2}))\s*$",
    re.IGNORECASE,
)

# A season named anywhere in a release: S2, S02, Season 2, 2nd Season.
_RELEASE_SEASON = re.compile(
    r"(?<![a-z0-9])(?:s0*(\d{1,2})(?![0-9])|season[ ._-]*0*(\d{1,2})(?![0-9])|"
    r"(\d{1,2})(?:st|nd|rd|th)[ ._-]*season)",
    re.IGNORECASE,
)

# Leading release-group tags: "[SubsPlease] ", "[Erai-raws] [Multi] ".
_GROUP_TAGS = re.compile(r"^\s*(?:\[[^\]]*\]\s*|\([^)]*\)\s*)+")


def parse_kitsu_id(id_: str) -> tuple[str, int | None] | None:
    """("7442", 5) for "kitsu:7442:5", ("7442", None) for "kitsu:7442"."""

    parts = str(id_ or "").split(":")

    if len(parts) < 2 or parts[0].lower() != "kitsu" or not parts[1].isdigit():
        return None

    episode = None
    if len(parts) >= 3:
        try:
            episode = int(parts[-1])
        except ValueError:
            return None

    return parts[1], episode


def split_title_season(title: str) -> tuple[str, int | None]:
    """("Shingeki no Kyojin", 2) for "Shingeki no Kyojin Season 2"."""

    match = _TITLE_SEASON.search(title or "")
    if not match:
        return title, None

    season = next(int(group) for group in match.groups() if group)
    return title[: match.start()].strip(" :-"), season


def strip_group_tags(release: str) -> str:
    return _GROUP_TAGS.sub("", release or "")


def release_seasons(release: str) -> set[int]:
    return {
        int(next(group for group in match.groups() if group))
        for match in _RELEASE_SEASON.finditer(release or "")
    }


def episode_matches(release: str, season: int, episode: int) -> bool:
    """
    The release is this episode: SxxEyy for this season, or an absolute
    number ("- 05", "E05", "Episode 5") when the release names this season
    or, for a first season, none.
    """

    release = strip_group_tags(release)

    if title_matches_episode(release, season, episode):
        return True

    seasons = release_seasons(release)
    if seasons and seasons != {season}:
        return False
    # For a later season, "Show - 05" without a season is the first one's.
    if season > 1 and not seasons:
        return False

    # title_matches_episode only reads absolute numbers as season 1.
    return title_matches_episode(_SEASON_MARKERS.sub(" ", release), 1, episode)


_SEASON_MARKERS = re.compile(
    r"(?<![a-z0-9])(?:s\d{1,2}(?![0-9e])|season[ ._-]*\d{1,2}(?![0-9])|"
    r"\d{1,2}(?:st|nd|rd|th)[ ._-]*season)",
    re.IGNORECASE,
)


def queries(title: str, episode: int | None) -> list[str]:
    """Search queries, most specific first: "Frieren 05", then the title."""

    if episode is None:
        return [title]
    return [f"{title} {episode:02d}", title]


async def resolve_kitsu(id_: str) -> dict:
    """
    Media details for a Kitsu ID, in the shape resolve_media returns, with
    ``type`` "anime" and ``imdb_id`` the Kitsu ID (used for caching).
    """

    parsed = parse_kitsu_id(id_)
    if parsed is None:
        raise HTTPException(status_code=400, detail=f"Invalid Kitsu ID: {id_}")

    kitsu_id, episode = parsed
    url = f"{get_settings().kitsu_api_base.rstrip('/')}/anime/{kitsu_id}"

    try:
        async with http_session(timeout=15, follow_redirects=True) as client:
            response = await client.get(url, headers={"Accept": "application/vnd.api+json"})
            if response.status_code == 404:
                raise HTTPException(status_code=404, detail=f"Unknown Kitsu ID {kitsu_id}")
            response.raise_for_status()
            attributes = (response.json().get("data") or {}).get("attributes") or {}
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning("Kitsu lookup failed for %s: %s", kitsu_id, type(exc).__name__)
        raise HTTPException(status_code=502, detail="Unable to resolve Kitsu metadata") from exc

    titles = attributes.get("titles") or {}
    names = [
        attributes.get("canonicalTitle"),
        titles.get("en_jp"),
        titles.get("en"),
        titles.get("en_us"),
        *(attributes.get("abbreviatedTitles") or []),
    ]
    names = [str(name).strip() for name in names if name and str(name).strip()]
    names = list(dict.fromkeys(names))

    if not names:
        raise HTTPException(status_code=404, detail=f"No title for Kitsu ID {kitsu_id}")

    # Search and match on the titles without "Season 2": releases name the
    # season their own way, or not at all.
    season = None
    bases = []
    for name in names:
        base, name_season = split_title_season(name)
        bases.append(base)
        season = season or name_season
    bases = list(dict.fromkeys(base for base in bases if base))

    year = None
    start = str(attributes.get("startDate") or "")
    if start[:4].isdigit():
        year = int(start[:4])

    is_movie = str(attributes.get("subtype") or "").lower() == "movie" or episode is None
    count = attributes.get("episodeCount")

    exists = True
    if episode is not None and isinstance(count, int) and count > 0:
        exists = episode <= max(count * 2, count + 10)

    media = {
        "type": ANIME,
        "imdb_id": f"kitsu:{kitsu_id}",
        "kitsu_id": kitsu_id,
        "title": bases[0],
        "year": year,
        "aliases": bases[1:] + names,
        "season": None if is_movie else (season or 1),
        "episode": None if is_movie else episode,
        "exists": exists,
    }

    logger.info(
        "=== RESOLVED ANIME === Kitsu %s: %s S%sE%s (aliases: %s)",
        kitsu_id,
        media["title"],
        media["season"],
        media["episode"],
        ", ".join(media["aliases"]),
    )

    return media
