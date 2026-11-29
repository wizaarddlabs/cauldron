"""French scene tags and titles with punctuation."""

import pytest

from app.filtering.matchers import (
    detect_languages,
    matches_excluded_languages,
    matches_required_languages,
)
from app.models import TorrentResult
from app.scrapers.title_matching import result_matches_request


def _result(title: str, source: str = "tpb") -> TorrentResult:
    return TorrentResult(title=title, info_hash="a" * 40, magnet="magnet:?", source=source)


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Dune.Part.Two.2024.MULTi.VFF.1080p.BluRay.x264-QTZ", {"french", "multi"}),
        ("Inside.Out.2.2024.MULTi.VFQ.2160p.WEB-DL.x265", {"french", "multi"}),
        ("Dune 2021 MULTi VF2 1080p BluRay", {"french", "multi"}),
        ("Oppenheimer.2023.TRUEFRENCH.1080p.WEB.H264-SUPPLY", {"french"}),
        ("Gladiator II 2024 VFI 1080p", {"french"}),
        ("Gladiator II 2024 VF 1080p", {"french"}),
        ("Le Fabuleux Destin 2001 VOF 1080p", {"french"}),
        ("Le.Comte.de.Monte-Cristo.2024.FRENCH.2160p.WEB-DL", {"french"}),
        # Original audio with French subtitles: not French audio.
        ("The.Bear.S03E01.VOSTFR.1080p.WEB.H264", set()),
    ],
)
def test_french_scene_tags(title, expected):
    assert detect_languages(title) == expected


def test_required_and_excluded_french():
    multi_vff = "Dune.Part.Two.2024.MULTi.VFF.1080p.BluRay.x264-QTZ"

    assert matches_required_languages(multi_vff, ["french"])
    assert matches_required_languages(multi_vff, ["multi"])
    assert not matches_excluded_languages(multi_vff, ["french"])
    assert not matches_required_languages("The.Bear.S03E01.VOSTFR.1080p", ["french"])


@pytest.mark.parametrize(
    ("title", "query", "year"),
    [
        ("Oppenheimer.2023.TRUEFRENCH.1080p.WEB.H264-SUPPLY", "Oppenheimer", 2023),
        ("Oppenheimer.2023.FRENCH.1080p.WEB.H264-SUPPLY", "Oppenheimer", 2023),
        ("Dune.Part.Two.2024.MULTi.VFF.1080p.BluRay.x264-QTZ", "Dune: Part Two", 2024),
        ("Dune.Part.Two.2024.1080p.BluRay.x264-QTZ", "Dune: Part Two", 2024),
        (
            "Mission.Impossible.Dead.Reckoning.Part.One.2023.2160p.WEB",
            "Mission: Impossible - Dead Reckoning Part One",
            2023,
        ),
        ("Spider-Man.Across.the.Spider-Verse.2023.1080p", "Spider-Man: Across the Spider-Verse", 2023),
        ("Who.Framed.Roger.Rabbit.1988.1080p", "Who Framed Roger Rabbit?", 1988),
    ],
)
def test_movie_titles_accepted(title, query, year):
    assert result_matches_request(_result(title), query, "movie", None, None, year=year)


@pytest.mark.parametrize(
    ("title", "query", "year"),
    [
        ("Dune.2021.1080p", "Dune: Part Two", 2024),
        ("Peter Pan 2003 1080p", "Peter", 2003),
        ("Cars.2.2011.1080p", "Cars", 2006),
    ],
)
def test_movie_titles_rejected(title, query, year):
    assert not result_matches_request(_result(title), query, "movie", None, None, year=year)


def test_french_episode_accepted():
    assert result_matches_request(
        _result("The.Bear.S03E01.MULTi.VFF.1080p.WEB.H264"), "The Bear", "series", "3", "1"
    )
