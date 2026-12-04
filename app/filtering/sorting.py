"""
Cauldron torrent sorting.

The user's sort_criteria list is authoritative.

Example:

    ["cached", "resolution", "seeders", "quality", "size"]

means:

    1. Cached before uncached
    2. Higher resolution first
    3. More seeders first
    4. Higher quality first
    5. Larger size first

The order of sort_criteria determines priority.
"""

import logging

from app.filtering.matchers import matches_required_languages
from app.models import TorrentResult
from app.season_packs import is_season_pack

logger = logging.getLogger(__name__)


# ---------------------------------------------------------
# NORMALIZATION
# ---------------------------------------------------------

def _normalize_criterion(value: str) -> str:
    """
    Normalize UI/API criterion names.

    Accepts variants such as:

        cache
        cached
        cache_status
        cache status
        Cache Status

    and normalizes them to:

        cached
    """

    value = str(value or "").strip().lower()

    aliases = {
        "cache": "cached",
        "cached": "cached",
        "cache_status": "cached",
        "cache-status": "cached",
        "cache status": "cached",
        "cachestatus": "cached",

        "resolution": "resolution",
        "quality": "quality",
        "quality_score": "quality",
        "quality-score": "quality",
        "quality score": "quality",

        "seeders": "seeders",
        "seeds": "seeders",
        "seed": "seeders",

        "leechers": "leechers",
        "leeches": "leechers",
        "leech": "leechers",

        "size": "size",
        "size_bytes": "size",
        "size-bytes": "size",

        "language": "language",
        "languages": "language",
        "lang": "language",
    }

    return aliases.get(value, value)


def _normalize_criteria(sort_criteria) -> list[str]:
    if not sort_criteria:
        return [
            "cached",
            "resolution",
            "seeders",
            "quality",
        ]

    if isinstance(sort_criteria, str):
        sort_criteria = sort_criteria.split(",")

    normalized = []

    for criterion in sort_criteria:
        value = _normalize_criterion(criterion)

        if value and value not in normalized:
            normalized.append(value)

    return normalized or [
        "cached",
        "resolution",
        "seeders",
        "quality",
    ]


# ---------------------------------------------------------
# CACHE
# ---------------------------------------------------------

def _cache_rank(
    torrent: TorrentResult,
    cache_status_map: dict | None,
) -> int:
    """
    Higher is better.

        cached     = 2
        unknown    = 1
        uncached   = 0

    Handles CacheStatus enum values as well as strings.
    """

    if not cache_status_map:
        return 1

    info_hash = str(
        getattr(torrent, "info_hash", "") or ""
    ).lower()

    status = cache_status_map.get(info_hash)

    if status is None:
        original_hash = getattr(
            torrent,
            "info_hash",
            "",
        )
        status = cache_status_map.get(
            original_hash
        )

    if status is None:
        return 1

    # Enum values such as:
    #
    # CacheStatus.CACHED
    #
    # become:
    #
    # "CacheStatus.CACHED"
    #
    # while normal strings become:
    #
    # "cached"

    status_string = str(
        getattr(status, "value", status)
    ).strip().lower()

    if status_string in {
        "cached",
        "cache",
        "true",
        "available",
    }:
        return 2

    if status_string in {
        "not_cached",
        "not-cached",
        "not cached",
        "uncached",
        "false",
        "unavailable",
    }:
        return 0

    if (
        "not_cached" in status_string
        or "not-cached" in status_string
        or "not cached" in status_string
        or "uncached" in status_string
    ):
        return 0

    if "cached" in status_string:
        return 2

    return 1


# ---------------------------------------------------------
# RESOLUTION
# ---------------------------------------------------------

def _resolution_score(
    torrent: TorrentResult,
) -> int:

    quality = str(
        getattr(torrent, "quality", "") or ""
    ).lower()

    title = str(
        getattr(torrent, "title", "") or ""
    ).lower()

    value = f"{quality} {title}"

    if "2160p" in value or "4k" in value:
        return 2160

    if "1440p" in value:
        return 1440

    if "1080p" in value:
        return 1080

    if "720p" in value:
        return 720

    if "576p" in value:
        return 576

    if "480p" in value:
        return 480

    if "360p" in value:
        return 360

    if "240p" in value:
        return 240

    return 0


# ---------------------------------------------------------
# QUALITY
# ---------------------------------------------------------

def _quality_score(
    torrent: TorrentResult,
) -> int:

    quality = str(
        getattr(torrent, "quality", "") or ""
    ).lower()

    title = str(
        getattr(torrent, "title", "") or ""
    ).lower()

    value = f"{quality} {title}"

    scores = {
        "remux": 100,
        "bluray": 90,
        "blu-ray": 90,
        "web-dl": 80,
        "web dl": 80,
        "webrip": 70,
        "web rip": 70,
        "hdtv": 60,
        "dvdrip": 50,
        "brrip": 40,
        "hdrip": 30,
        "cam": 10,
        "ts": 5,
        "telesync": 5,
    }

    for key, score in scores.items():
        if key in value:
            return score

    return 0


# ---------------------------------------------------------
# SORT VALUE
# ---------------------------------------------------------

def _sort_value(
    torrent: TorrentResult,
    criterion: str,
    cache_status_map: dict | None,
    preferred_languages: list[str] | None = None,
):
    criterion = _normalize_criterion(
        criterion
    )

    if criterion == "cached":
        return _cache_rank(
            torrent,
            cache_status_map,
        )

    if criterion == "resolution":
        return _resolution_score(
            torrent
        )

    if criterion == "seeders":
        return (
            getattr(
                torrent,
                "seeders",
                0,
            )
            or 0
        )

    if criterion == "leechers":
        return (
            getattr(
                torrent,
                "leechers",
                0,
            )
            or 0
        )

    if criterion == "size":
        return (
            getattr(
                torrent,
                "size_bytes",
                0,
            )
            or 0
        )

    if criterion == "quality":
        return _quality_score(
            torrent
        )

    if criterion == "language":
        # 1 for a release in one of the preferred languages. Without
        # preferred languages, every release ties.
        return int(
            bool(preferred_languages)
            and matches_required_languages(torrent.title, preferred_languages)
        )

    return 0


def with_language_criterion(
    criteria: list[str],
    preferred_languages: list[str] | None,
) -> list[str]:
    """
    Sort criteria with "language" added straight after cache status (or
    first, if cache status isn't used) when preferred languages are set but
    the criteria don't mention language. Configs saved before language was a
    sort option chose preferred languages expecting them to count.
    """

    criteria = _normalize_criteria(criteria)

    if not preferred_languages or "language" in criteria:
        return criteria

    at = criteria.index("cached") + 1 if "cached" in criteria else 0
    return [*criteria[:at], "language", *criteria[at:]]


# ---------------------------------------------------------
# SORT
# ---------------------------------------------------------

def sort_torrents(
    torrents: list[TorrentResult],
    sort_criteria: list[str] | None = None,
    sort_order: str = "desc",
    allow_season_packs: bool = False,
    cache_status_map: dict | None = None,
    preferred_languages: list[str] | None = None,
) -> list[TorrentResult]:

    if not torrents:
        return []

    criteria = _normalize_criteria(
        sort_criteria
    )

    # -----------------------------------------------------
    # SEASON PACK FILTER
    # -----------------------------------------------------

    if not allow_season_packs:
        torrents = [
            torrent
            for torrent in torrents
            if not _is_season_pack(
                torrent.title
            )
        ]

    if not torrents:
        return []

    # -----------------------------------------------------
    # SORT
    # -----------------------------------------------------

    reverse = (
        str(sort_order or "desc")
        .strip()
        .lower()
        == "desc"
    )

    # Python tuple sorting gives us exactly what we want:
    #
    # ["cached", "resolution", "seeders"]
    #
    # becomes:
    #
    # (
    #     cache_rank,
    #     resolution,
    #     seeders,
    # )
    #
    # Therefore cache is ONLY the primary criterion if
    # the user actually put it first.
    #
    # If the user instead chooses:
    #
    # ["resolution", "cached", "seeders"]
    #
    # resolution becomes primary and cache becomes a
    # tiebreaker.
    #
    # This is the important difference from the old sorter.

    def sort_key(torrent):
        return tuple(
            _sort_value(
                torrent,
                criterion,
                cache_status_map,
                preferred_languages,
            )
            for criterion in criteria
        )

    sorted_results = sorted(
        torrents,
        key=sort_key,
        reverse=reverse,
    )

    # -----------------------------------------------------
    # DEBUG
    # -----------------------------------------------------

    logger.debug(
        "Sort criteria: %s | order: %s",
        criteria,
        "DESC" if reverse else "ASC",
    )

    if logger.isEnabledFor(logging.DEBUG):
        for index, torrent in enumerate(
            sorted_results[:20],
            start=1,
        ):
            values = tuple(
                _sort_value(
                    torrent,
                    criterion,
                    cache_status_map,
                )
                for criterion in criteria
            )

            logger.debug(
                f"SORT #{index:02d}: "
                f"{values} | "
                f"cached={_cache_rank(torrent, cache_status_map)} | "
                f"resolution={_resolution_score(torrent)} | "
                f"seeders={getattr(torrent, 'seeders', 0) or 0} | "
                f"quality={_quality_score(torrent)} | "
                f"title={torrent.title}"
            )

    return sorted_results


# ---------------------------------------------------------
# SEASON PACK DETECTION
# ---------------------------------------------------------

def _is_season_pack(
    title: str,
) -> bool:

    return is_season_pack(title)
