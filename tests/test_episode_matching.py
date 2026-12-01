"""Matching release names to the requested episode (v0.9.11)."""

import pytest

from app.filtering.episodes import title_matches_episode


@pytest.mark.parametrize(
    ("title", "season", "episode", "expected"),
    [
        ("Show.S03E05.1080p.WEB", 3, 5, True),
        ("Show S3E5 720p", 3, 5, True),
        ("Show.S03.E05.1080p", 3, 5, True),
        ("Show.S03E04E05.1080p", 3, 5, True),
        ("Show 3x05 HDTV", 3, 5, True),
        ("Show.S01E10.1080p", 1, 1, False),      # no prefix matches
        ("Show S1E11 720p", 1, 1, False),
        ("Show 11x01 HDTV", 1, 1, False),
        ("Show.S03E05.1080p", 2, 5, False),
        # Anime / absolute numbering, season 1 only
        ("[SubsPlease] Shigatsu wa Kimi no Uso - 11 (1080p) [ABCD1234].mkv", 1, 11, True),
        ("[Group] Your Lie in April - 11v2 [1080p]", 1, 11, True),
        ("Your Lie in April Episode 11 1080p", 1, 11, True),
        ("Your Lie in April E11 1080p", 1, 11, True),
        ("[SubsPlease] Shigatsu wa Kimi no Uso - 01 (1080p)", 1, 11, False),
        ("[SubsPlease] Shigatsu wa Kimi no Uso - 111 (1080p)", 1, 11, False),
        ("Show - 11 [1080p]", 2, 11, False),
        ("Show S02 E11 1080p", 1, 11, False),
    ],
)
def test_title_matches_episode(title, season, episode, expected):
    assert title_matches_episode(title, season, episode) is expected

