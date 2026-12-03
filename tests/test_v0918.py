"""v0.9.18: movie collections play the requested film, not the largest one."""

from starlette.requests import Request

from app.api.stream_format import build_stream
from app.api.stremio import _requested_year
from app.models import TorrentResult
from app.season_packs import is_movie_collection, pick_main_file

TRILOGY = [
    ("Matrix Trilogy/The Matrix (1999) 1080p.mkv", 9_000_000_000),
    ("Matrix Trilogy/The Matrix Reloaded (2003) 1080p.mkv", 11_000_000_000),
    ("Matrix Trilogy/The Matrix Revolutions (2003) 1080p.mkv", 10_000_000_000),
    ("Matrix Trilogy/info.nfo", 1000),
]


def test_collection_plays_the_requested_years_film():
    assert pick_main_file(TRILOGY) == 1                 # largest without a year
    assert pick_main_file(TRILOGY, year=1999) == 0
    # No file carries the year: still the largest video.
    assert pick_main_file(TRILOGY, year=1985) == 1
    # The year only in the folder name doesn't count.
    files = [("Saga 1999-2003/Part One.mkv", 5), ("Saga 1999-2003/Part Two.mkv", 9)]
    assert pick_main_file(files, year=1999) == 1


def test_collection_detection():
    assert is_movie_collection("The Matrix Trilogy 1999-2003 REMASTERED 1080p")
    assert is_movie_collection("Alien Quadrilogy 1080p")
    assert is_movie_collection("Back to the Future 1985 1989 1990 1080p")
    assert not is_movie_collection("The Matrix 1999 2160p UHD BluRay")
    # A year in the title looks like a collection; harmless, since the file
    # carrying the film's year (or else the largest) is still the one played.
    assert pick_main_file([("Blade Runner 2049 (2017).mkv", 1)], year=2017) == 0


def _stream(title, year):
    torrent = TorrentResult(title=title, info_hash="a" * 40, magnet="m", source="x")
    return build_stream(
        torrent,
        cache_status_map={},
        has_debrid=True,
        base_url="https://c",
        config="cfg",
        provider="torbox",
        movie_year=year,
    )


def test_collection_stream_url_carries_the_year():
    assert _stream("The Matrix Trilogy 1999-2003 1080p", 1999)["url"].endswith(
        "/playback/torbox/" + "a" * 40 + "?year=1999"
    )
    assert "?" not in _stream("The Matrix 1999 1080p", None)["url"]


def test_requested_year_parsing():
    def request(query):
        return Request({"type": "http", "query_string": query.encode(), "headers": []})

    assert _requested_year(request("year=1999")) == 1999
    assert _requested_year(request("")) is None
    for bad in ("year=abc", "year=99999"):
        try:
            _requested_year(request(bad))
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 400
        else:
            raise AssertionError(bad)
