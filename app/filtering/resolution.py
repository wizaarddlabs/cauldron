"""
Resolution detection for the resolution filter.

Every resolution the setup page offers is recognised, plus "unknown" for
release names that carry no resolution tag. SD-only sources (DVDRip, SDTV,
XviD...) count as 480p when the name gives no number.
"""

import re

# Most specific first: a name is given the first resolution that matches.
RESOLUTION_PATTERNS = {
    "2160p": [r"\b2160[pi]\b", r"\b4k\b", r"\buhd\b"],
    "1440p": [r"\b1440[pi]\b", r"\bqhd\b"],
    "1080p": [r"\b1080[pi]\b", r"\bfullhd\b", r"\bfhd\b"],
    "720p": [r"\b720[pi]\b"],
    "576p": [r"\b576[pi]\b"],
    "480p": [
        r"\b480[pi]\b",
        r"\bsd\b",
        r"\bsdtv\b",
        r"\bdvd(?:rip|scr|r|5|9)?\b",
        r"\bxvid\b",
        r"\bdivx\b",
    ],
    "360p": [r"\b360[pi]\b"],
    "240p": [r"\b240[pi]\b"],
}

UNKNOWN_RESOLUTION = "unknown"

_COMPILED = {
    resolution: [re.compile(pattern, re.IGNORECASE) for pattern in patterns]
    for resolution, patterns in RESOLUTION_PATTERNS.items()
}


def detect_resolution(title: str) -> str | None:
    """The resolution named in ``title`` (e.g. "2160p"), or None."""

    title = str(title or "")

    for resolution, patterns in _COMPILED.items():
        if any(pattern.search(title) for pattern in patterns):
            return resolution

    return None


def matches_resolution(title: str, allowed: list[str]) -> bool:
    """
    True if the release's resolution is one of ``allowed``.

    "unknown" in ``allowed`` lets through names without a resolution tag.
    Values the filter doesn't know are ignored; if none are known, nothing
    is filtered.
    """

    wanted = {str(value).strip().lower() for value in allowed or []}
    wanted &= set(RESOLUTION_PATTERNS) | {UNKNOWN_RESOLUTION}

    if not wanted:
        return True

    return (detect_resolution(title) or UNKNOWN_RESOLUTION) in wanted
