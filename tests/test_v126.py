import pytest

from app.models import TorrentResult
from app.scrapers.title_matching import result_matches_request


def _result(title, source="eztv"):
    return TorrentResult(title=title, info_hash="a" * 40, magnet="magnet:?", source=source)


@pytest.mark.parametrize(
    "title",
    [
        "Tyler Perrys Sistas S10E22 1080p WEB h264-EDITH",
        "Tyler.Perrys.Sistas.S10E22.720p.HEVC.x265-MeGusta",
        "Tyler Perry's Sistas S10E22 720p WEB",
        "[EZTV] Tyler Perrys Sistas S10E22 480p",
    ],
)
def test_owner_prefix_accepted_from_id_backed_source(title):
    assert result_matches_request(_result(title), "Sistas", "series", "10", "22")


def test_owner_prefix_still_checks_episode():
    result = _result("Tyler Perrys Sistas S10E21 1080p WEB")
    assert not result_matches_request(result, "Sistas", "series", "10", "22")


def test_owner_prefix_rejected_from_keyword_search_source():
    result = _result("Tyler Perrys Sistas S10E22 1080p WEB", source="knaben")
    assert not result_matches_request(result, "Sistas", "series", "10", "22")


def test_non_possessive_prefix_still_rejected():
    result = _result("Monarch Legacy of Monsters S01E01 1080p")
    assert not result_matches_request(result, "Monster", "series", "1", "1")


def test_prefix_longer_than_three_words_rejected():
    result = _result("One Two Three Fours Sistas S10E22 1080p")
    assert not result_matches_request(result, "Sistas", "series", "10", "22")


def test_marvels_prefix():
    result = _result("Marvels.Daredevil.S01E01.1080p.WEB", source="comet")
    assert result_matches_request(result, "Daredevil", "series", "1", "1")
