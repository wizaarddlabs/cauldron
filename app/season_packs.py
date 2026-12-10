"""
Season packs: recognise them in release names, and pick the requested
episode's file out of a pack's file list at playback.

A pack is a release for one or more whole seasons rather than an episode:

    The.Bear.S03.1080p.WEB.H264          season 3
    The Bear Season 3 Complete 1080p     season 3
    The.Bear.S01-S03.1080p               seasons 1-3
    Show Seasons 1 to 4 1080p            seasons 1-4
    Show Complete Series 1080p           every season
    Serie Saison 2 FRENCH 1080p          season 2

A name with an episode marker (S03E01, 3x01) is an episode release, not a
pack.

Russian trackers (RuTracker style) write the season and episodes in words:

    Название / Title / Сезон: 1 / Серии: 1-30 из 30 [2021 WEB-DL 1080p]

"Сезон: 1" is season 1 and "Серии: 1-30 из 30" episodes 1-30 of 30. Such
a release is a pack covering only the episodes it lists; "Серии: 5 из 30"
is a single episode, not a pack.
"""

from __future__ import annotations

import re
from pathlib import PurePosixPath

# Every season (a complete-series pack with no season numbers).
ALL_SEASONS = frozenset({-1})

_EPISODE_MARKER = re.compile(
    r"(?<![a-z0-9])(?:s\d{1,2}[ ._-]?e\d{1,3}|\d{1,2}x\d{2,3})(?![0-9])",
    re.IGNORECASE,
)

_SEASON_WORD = r"(?:seasons?|saisons?|temporadas?|stagion[ei]|сезон[ыа]?)"

# S01-S03, S01-03, S01 - S03, S01.S03 (a range of season tokens)
_S_RANGE = re.compile(
    r"(?<![a-z0-9])s(\d{1,2})(?:[ ._]*(?:-|to|a)[ ._]*s?|[ ._-]*s)(\d{1,2})(?![0-9a-z])",
    re.IGNORECASE,
)
# Season 1-3, Seasons 1 to 3, Saison 1 a 3, Сезон: 1-3
_WORD_RANGE = re.compile(
    rf"(?<![a-z0-9]){_SEASON_WORD}[ ._:-]*(\d{{1,2}})[ ._-]*(?:-|to|a|&|and)[ ._-]*(\d{{1,2}})(?![0-9])",
    re.IGNORECASE,
)
# S03 (on its own, not S03E01)
_S_SINGLE = re.compile(r"(?<![a-z0-9])s(\d{1,2})(?![0-9a-z])", re.IGNORECASE)
# Season 3, Saison 03
_WORD_SINGLE = re.compile(rf"(?<![a-z0-9]){_SEASON_WORD}[ ._:-]*(\d{{1,2}})(?![0-9])", re.IGNORECASE)

# Серии: 1-30 из 30 / Серия: 5 / Серии: 1-10 (Russian tracker episode lists)
_RU_EPISODES = re.compile(
    r"(?<![а-яё0-9])сери[ияй][ \t]*:?[ \t]*(\d{1,4})(?:[ \t]*-[ \t]*(\d{1,4}))?",
    re.IGNORECASE,
)


def listed_episodes(title: str | None) -> tuple[int, int] | None:
    """First and last episode a Russian-style "Серии: A-B" lists, if any."""

    match = _RU_EPISODES.search(str(title or ""))
    if not match:
        return None
    first = int(match.group(1))
    last = int(match.group(2) or first)
    return (first, last) if first <= last else None


def listed_single_episode(title: str | None) -> tuple[int, int] | None:
    """(season, episode) for a Russian-style single-episode release name."""

    episodes = listed_episodes(title)
    if not episodes or episodes[0] != episodes[1]:
        return None
    seasons = {int(m.group(1)) for m in _WORD_SINGLE.finditer(str(title or ""))}
    if len(seasons) != 1:
        return None
    return seasons.pop(), episodes[0]

_COMPLETE_SERIES = re.compile(
    r"(?<![a-z0-9])(?:complete[ ._-]*(?:series|collection|box[ ._-]*set)|series[ ._-]*complete|"
    r"int[eé]grale|serie[ ._-]*completa)(?![a-z])",
    re.IGNORECASE,
)


def pack_seasons(title: str | None) -> frozenset[int] | None:
    """
    The seasons a season-pack release covers, ``ALL_SEASONS`` for a
    complete-series pack without season numbers, or ``None`` if the name is
    not a season pack.
    """

    title = str(title or "")

    if not title or _EPISODE_MARKER.search(title) or listed_single_episode(title):
        return None

    seasons: set[int] = set()

    for pattern in (_S_RANGE, _WORD_RANGE):
        for match in pattern.finditer(title):
            first, last = int(match.group(1)), int(match.group(2))
            if 0 < first <= last <= first + 50:
                seasons.update(range(first, last + 1))

    for pattern in (_S_SINGLE, _WORD_SINGLE):
        for match in pattern.finditer(title):
            number = int(match.group(1))
            if number > 0:
                seasons.add(number)

    if seasons:
        return frozenset(seasons)

    if _COMPLETE_SERIES.search(title):
        return ALL_SEASONS

    return None


def is_season_pack(title: str | None) -> bool:
    return pack_seasons(title) is not None


def pack_covers_season(
    title: str | None,
    season: str | int | None,
    episode: str | int | None = None,
) -> bool:
    """
    True if ``title`` is a season pack that includes ``season`` (and, when
    the pack lists its episodes, ``episode``).
    """

    seasons = pack_seasons(title)

    if seasons is None:
        return False

    if seasons is not ALL_SEASONS:
        try:
            if int(season) not in seasons:
                return False
        except (TypeError, ValueError):
            return False

    episodes = listed_episodes(title)
    if episodes is not None and episode is not None:
        try:
            return episodes[0] <= int(episode) <= episodes[1]
        except (TypeError, ValueError):
            return False

    return True


# ---------------------------------------------------------
# EPISODE FILE SELECTION
# ---------------------------------------------------------

_VIDEO_EXTENSIONS = {
    ".mkv", ".mp4", ".avi", ".m4v", ".mov", ".ts", ".m2ts", ".wmv", ".webm", ".mpg", ".mpeg",
}



def may_be_video(name: str) -> bool:
    """False for a file name whose extension shows it isn't a video (.nfo, .jpg)."""

    suffix = PurePosixPath(str(name or "").replace("\\", "/").lower()).suffix
    return not suffix or suffix in _VIDEO_EXTENSIONS


_SUBTITLE_DIR = re.compile(r"^(?:subs?|subtitles?|subtitulos|legendas)$", re.IGNORECASE)


def _in_subtitle_folder(path: str) -> bool:
    """True for a file inside a Subs/Subtitles folder: never the main video."""

    return any(_SUBTITLE_DIR.match(part) for part in PurePosixPath(path).parts[:-1])


_SAMPLE = re.compile(r"(?<![a-z])(?:sample|trailer|extras?|featurettes?)(?![a-z])", re.IGNORECASE)


def _episode_file_patterns(season: int, episode: int) -> list[re.Pattern]:
    """Strongest first: explicit SxxEyy / NxNN, then a bare episode number."""

    exact = [
        # S03E05, S3E5, S03.E05, S03E04E05 / S03E04-E05 (multi-episode files)
        rf"(?<![a-z0-9])s0*{season}[ ._-]?(?:e\d{{1,3}}[ ._-]?-?)*e0*{episode}(?!\d)",
        rf"(?<![a-z0-9])0*{season}x0*{episode}(?!\d)",
    ]
    loose = [
        # Episode 5, Ep05, E05 (inside a single-season pack)
        rf"(?<![a-z0-9])(?:episode|ep|e)[ ._-]?0*{episode}(?!\d)",
        # Anime: "[Group] Show - 05 (1080p).mkv", "Show - 05v2.mkv"
        rf"\s-\s0*{episode}(?:v\d)?(?=\s|\[|\(|\.|$)",
    ]
    return [re.compile(p, re.IGNORECASE) for p in exact], [
        re.compile(p, re.IGNORECASE) for p in loose
    ]


def pick_episode_file(
    files: list[tuple[str, int | None]],
    season: str | int,
    episode: str | int,
) -> int | None:
    """
    Index (into ``files``) of the requested episode's video file, or None.

    ``files`` is a list of ``(path_or_name, size_bytes)``. Explicit
    SxxEyy / NxNN names win over bare episode numbers; samples and extras
    are skipped; among several matches the largest file wins.
    """

    try:
        season_num, episode_num = int(season), int(episode)
    except (TypeError, ValueError):
        return None

    exact, loose = _episode_file_patterns(season_num, episode_num)

    def is_candidate(name: str) -> bool:
        suffix = PurePosixPath(name.lower()).suffix
        return (
            (not suffix or suffix in _VIDEO_EXTENSIONS)
            and not _SAMPLE.search(name)
            and not _in_subtitle_folder(name)
        )

    def other_season(path: str) -> bool:
        # A bare "E05" only counts when the path doesn't name another season.
        return any(
            int(match.group(1)) != season_num
            for match in re.finditer(r"(?<![a-z0-9])(?:s|season[ ._-]*)0*(\d{1,2})(?![0-9])", path, re.I)
        )

    for patterns, strict in ((exact, True), (loose, False)):
        matches = []

        for index, (name, size) in enumerate(files):
            path = str(name or "").replace("\\", "/")
            if not path or not is_candidate(path):
                continue

            base = PurePosixPath(path).name
            if not any(p.search(base) for p in patterns):
                continue

            if not strict and other_season(path):
                continue

            matches.append((size or 0, index))

        if matches:
            return max(matches)[1]

    return None


def names_an_episode(path: str) -> bool:
    """True if a file name carries an episode marker (S03E05, 3x05)."""

    return bool(_EPISODE_MARKER.search(PurePosixPath(str(path or "").replace("\\", "/")).name))


def video_files(files: list[tuple[str, int | None]]) -> list[int]:
    """Indexes of the files that are playable videos (no samples, extras or Subs folders)."""

    found = []
    for index, (name, _size) in enumerate(files):
        path = str(name or "").replace("\\", "/")
        if PurePosixPath(path.lower()).suffix not in _VIDEO_EXTENSIONS:
            continue
        if _SAMPLE.search(PurePosixPath(path).name) or _in_subtitle_folder(path):
            continue
        found.append(index)
    return found


_COLLECTION = re.compile(
    r"(?<![a-z])(?:trilogy|duology|tetralogy|quadrilogy|pentalogy|hexalogy|"
    r"collection|anthology|saga|franchise|box[ ._-]?set|complete[ ._-]?series)(?![a-z])",
    re.IGNORECASE,
)
_YEAR = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")


def is_movie_collection(title: str | None) -> bool:
    """True for a torrent that bundles several films (a trilogy, a box set)."""

    title = str(title or "")
    return bool(_COLLECTION.search(title)) or len(set(_YEAR.findall(title))) >= 2


def pick_main_file(
    files: list[tuple[str, int | None]],
    year: int | None = None,
) -> int | None:
    """
    Index (into ``files``) of a torrent's main video: the largest video
    file that isn't a sample or extra. Torrents often carry .txt, .nfo or
    image files listed before the film, so the first file can't be assumed.

    ``year`` picks one film out of a collection: videos whose file name
    carries that year win over larger ones that don't (a trilogy's sequel).
    None when no file looks like a video.
    """

    best: tuple[int, int, int] | None = None
    wanted = str(year) if year else None

    for index, (name, size) in enumerate(files):
        path = str(name or "").replace("\\", "/")
        if PurePosixPath(path.lower()).suffix not in _VIDEO_EXTENSIONS:
            continue
        basename = PurePosixPath(path).name
        if _SAMPLE.search(basename) or _in_subtitle_folder(path):
            continue

        year_match = 1 if wanted and wanted in _YEAR.findall(basename) else 0
        candidate = (year_match, size or 0, -index)
        if best is None or candidate > best:
            best = candidate

    return None if best is None else -best[2]
