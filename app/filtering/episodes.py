"""
Does a release name match the requested episode?

    Show.S03E05.1080p / Show S3E5 / Show.S03.E05 / S03E04E05 / 3x05
    Season 1 only (anime and other absolute numbering):
    [Group] Show - 05 [1080p] / Show Episode 5 / Show E05 / Show Ep.05

Numbers must match exactly: S01E1 does not match S01E10, and 1x01 does not
match 11x01.
"""

from __future__ import annotations

import re

from app.season_packs import listed_single_episode

# Any season marker, to reject a bare episode number that names another season.
_SEASON_MARKER = re.compile(r"(?<![a-z0-9])(?:s|season[ ._-]*)0*(\d{1,2})(?![0-9])", re.IGNORECASE)


def _exact_patterns(season: int, episode: int) -> list[re.Pattern]:
    return [
        # S03E05, S3E5, S03.E05, S03 E05, multi-episode S03E04E05 / S03E04-E05
        re.compile(
            rf"(?<![a-z0-9])s0*{season}[ ._-]?(?:e\d{{1,4}}[ ._-]?-?)*e0*{episode}(?![0-9])",
            re.IGNORECASE,
        ),
        # 3x05
        re.compile(rf"(?<![a-z0-9])0*{season}x0*{episode}(?![0-9])", re.IGNORECASE),
    ]


def _absolute_patterns(episode: int) -> list[re.Pattern]:
    return [
        # Episode 5, Ep05, Ep.05, E05
        re.compile(rf"(?<![a-z0-9])(?:episode|ep|e)[ ._-]?0*{episode}(?![0-9])", re.IGNORECASE),
        # Anime style: "Show - 05 [1080p]", "Show - 05v2", "Show - 05 (BD)"
        re.compile(rf"\s-\s0*{episode}(?:v\d)?(?=\s|\[|\(|\.|$)", re.IGNORECASE),
    ]


# S02E01-E10, S02E01-10, S02E01 to E10. The end can't be followed by "p"/"i"
# (S01E05-720p is one episode and a resolution, not a range).
_EPISODE_RANGE = re.compile(
    r"(?<![a-z0-9])s0*(\d{1,2})[ ._-]?e0*(\d{1,3})[ ._]*(?:-|~|to)[ ._]*e?0*(\d{1,3})(?![0-9pi])",
    re.IGNORECASE,
)

# SxxEaa followed by another episode number: S01E08E09, S01E08-E09.
_EPISODE_CHAIN = re.compile(
    r"(?<![a-z0-9])s0*\d{1,2}[ ._-]?e\d{1,3}[ ._-]?-?e\d{1,3}(?![0-9])",
    re.IGNORECASE,
)


def _ranges(title: str):
    """(season, first, last) for each episode range the title names."""

    for match in _EPISODE_RANGE.finditer(title):
        season, first, last = (int(group) for group in match.groups())
        if first < last <= first + 50:
            yield season, first, last


def is_multi_episode(title: str | None) -> bool:
    """
    True if the release names more than one episode (S01E08E09,
    S02E01-E10): its files have to be picked per episode, like a pack's.
    """

    title = str(title or "")
    return bool(_EPISODE_CHAIN.search(title)) or any(True for _ in _ranges(title))


def title_matches_episode(title: str | None, season: int, episode: int) -> bool:
    title = str(title or "")

    if any(pattern.search(title) for pattern in _exact_patterns(season, episode)):
        return True

    # Russian trackers: "Сезон: 1 / Серии: 5 из 30".
    if listed_single_episode(title) == (season, episode):
        return True

    if any(
        range_season == season and first <= episode <= last
        for range_season, first, last in _ranges(title)
    ):
        return True

    # Absolute episode numbers only stand for season 1, and only when the name
    # doesn't name a different season.
    if season != 1:
        return False

    if any(int(m.group(1)) != season for m in _SEASON_MARKER.finditer(title)):
        return False

    return any(pattern.search(title) for pattern in _absolute_patterns(episode))
