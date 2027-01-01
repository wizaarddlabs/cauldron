"""
Releases that can't be the film or episode asked for, judged from the name:

- trailers and teasers, which are posted under the film's title;
- home-video rips (WEB-DL, BluRay, ...) of a film still in its cinema run,
  before any real one can exist. Fakers post these under real group names
  as soon as a big film opens.
"""

import re
from datetime import UTC, date, datetime, timedelta

# How long after its release date a film counts as cinema-only. Studios
# rarely put a film out digitally sooner.
CINEMA_WINDOW = timedelta(days=30)

_TRAILER = {"trailer", "trailers", "teaser", "трейлер", "тизер", "tráiler", "bandeannonce"}

# Copies made in the cinema: these exist while a film is only in cinemas.
_CINEMA_SOURCES = {
    "cam", "camrip", "hdcam", "ts", "tsrip", "hdts", "telesync", "pdvd", "predvd",
    "tc", "hdtc", "telecine", "scr", "screener", "dvdscr",
}

# Copies made from a home release, which a film in cinemas doesn't have yet.
_HOME_SOURCES = {
    "web", "webdl", "webrip", "bluray", "bdrip", "brrip", "bdremux", "remux",
    "dvdrip", "hdrip",
}


def _tokens(name: str) -> list[str]:
    name = name.lower()
    # Join split spellings first: "WEB-DL", "Blu-Ray", "bande-annonce".
    name = re.sub(r"\bweb[\s._-]+dl\b", "webdl", name)
    name = re.sub(r"\bblu[\s._-]+ray\b", "bluray", name)
    name = re.sub(r"\bbande[\s._-]+annonce\b", "bandeannonce", name)
    return re.findall(r"\w+", name)


def _release_tokens(name: str, requested_title: str) -> set[str]:
    """The name's words, less those of the title asked for ("Charlotte's Web")."""

    return set(_tokens(name)) - set(_tokens(requested_title or ""))


def is_trailer(name: str, requested_title: str) -> bool:
    return bool(_release_tokens(name, requested_title) & _TRAILER)


def source_kind(name: str, requested_title: str) -> str | None:
    """"cinema", "home" or None (no source named)."""

    words = _release_tokens(name, requested_title)
    if words & _CINEMA_SOURCES:
        return "cinema"
    if words & _HOME_SOURCES:
        return "home"
    return None


def release_date(value) -> date | None:
    """Cinemeta's "released" ("2026-12-18T00:00:00.000Z") as a date."""

    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def in_cinema_window(released, today: date | None = None) -> bool:
    released = release_date(released)
    if released is None:
        return False
    today = today or datetime.now(UTC).date()
    return today < released + CINEMA_WINDOW


def drop_impossible(results, media: dict, today: date | None = None):
    """
    ``results`` without trailers, and without home-video rips of a film in
    its cinema run. Returns (kept, trailers, premature).

    A film released straight to streaming has real WEB-DLs on day one and
    no cams, so home-video rips are only dropped when cam-type copies
    confirm the film opened in cinemas.
    """

    title = media.get("title") or ""
    kept = [r for r in results if not is_trailer(r.title, title)]
    trailers = len(results) - len(kept)

    premature = 0
    if media.get("type") == "movie" and in_cinema_window(media.get("released"), today):
        kinds = [source_kind(r.title, title) for r in kept]
        if "cinema" in kinds:
            before = len(kept)
            kept = [r for r, kind in zip(kept, kinds, strict=True) if kind != "home"]
            premature = before - len(kept)

    return kept, trailers, premature
