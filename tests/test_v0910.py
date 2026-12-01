"""v0.9.10: resolution and codec filters, filter reasons, hidden-results notice."""

import logging

import pytest
from fastapi.testclient import TestClient

from app.api import stremio
from app.filtering.matchers import matches_codec
from app.filtering.pipeline import FilterPipeline
from app.filtering.resolution import detect_resolution, matches_resolution
from app.main import app
from app.models import TorrentResult

CONFIG_ID = "0123456789abcdef0123456789abcdef"
ALL_RESOLUTIONS = ["2160p", "1440p", "1080p", "720p", "576p", "480p", "360p", "240p", "unknown"]
ALL_CODECS = ["hevc", "h264", "av1", "remux"]


def torrent(title, info_hash="a" * 40):
    return TorrentResult(title=title, info_hash=info_hash, magnet="magnet:?", source="x")


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Show.S01E01.2160p.WEB", "2160p"),
        ("Show S01E01 4K HDR", "2160p"),
        ("Show.S01E01.1440p", "1440p"),
        ("Show.S01E01.1080i.HDTV", "1080p"),
        ("Show.S01E01.720p.WEB", "720p"),
        ("Show.S01E01.576p", "576p"),
        ("Show.S01E01.480p.x264-mSD", "480p"),
        ("Quincy.M.E.S07E01.DVDRip.XviD", "480p"),
        ("Show S01E01 SDTV", "480p"),
        ("Show.S01E01.360p", "360p"),
        ("Show S01E01 WEB-DL", None),
    ],
)
def test_detects_every_offered_resolution(title, expected):
    assert detect_resolution(title) == expected


def test_default_resolutions_keep_everything():
    for title in ("Show.S01E01.480p", "Show S01E01 WEB-DL", "Show.S01E01.DVDRip.XviD", "Show.S01E01.1080p"):
        assert matches_resolution(title, ALL_RESOLUTIONS), title


def test_resolution_choices_still_filter():
    assert not matches_resolution("Show.S01E01.480p", ["1080p", "2160p"])
    assert not matches_resolution("Show S01E01 WEB-DL", ["1080p"])
    assert matches_resolution("Show S01E01 WEB-DL", ["1080p", "unknown"])
    assert matches_resolution("Show.S01E01.480p", ["480p"])


def test_codec_filter():
    # Every codec ticked: nothing filtered, even untagged or XviD releases.
    for title in ("Show S01E01 WEB-DL", "Show.DVDRip.XviD", "Show 1080p AVC"):
        assert matches_codec(title, ALL_CODECS), title
    # A narrower choice filters tagged releases and keeps untagged ones.
    assert matches_codec("Show.1080p.x265", ["hevc"])
    assert not matches_codec("Show.1080p.x264", ["hevc"])
    assert not matches_codec("Show 1080p AVC", ["hevc"])
    assert matches_codec("Show 1080p WEB-DL", ["hevc"])


def test_pipeline_counts_what_each_filter_removed():
    pipeline = FilterPipeline({"resolution": ["2160p"], "min_seeders": 5})
    kept = pipeline.apply([
        torrent("A.2160p", "1" * 40).model_copy(update={"seeders": 9}),
        torrent("B.1080p", "2" * 40).model_copy(update={"seeders": 9}),
        torrent("C.720p", "3" * 40).model_copy(update={"seeders": 9}),
        torrent("D.2160p", "4" * 40).model_copy(update={"seeders": 1}),
    ])

    assert [t.title for t in kept] == ["A.2160p"]
    assert pipeline.dropped == {"resolution": 2, "seeders": 1}


def _stream(monkeypatch, cfg, titles):
    async def resolve(type_, id_):
        return {"type": "movie", "imdb_id": "tt1", "title": "Movie", "year": 2024,
                "aliases": [], "season": None, "episode": None}

    async def search_all(*args, **kwargs):
        return [torrent(f"Movie 2024 {t}", f"{i:040d}") for i, t in enumerate(titles)]

    monkeypatch.setattr(stremio, "load_config", lambda _: cfg)
    monkeypatch.setattr(stremio, "resolve_media", resolve)
    monkeypatch.setattr(stremio, "search_all", search_all)

    return TestClient(app).get(f"/{CONFIG_ID}/stream/movie/tt1.json").json()["streams"]


def test_notice_when_filters_hide_every_result(monkeypatch, caplog):
    with caplog.at_level(logging.INFO, logger="app.api.stremio"):
        streams = _stream(monkeypatch, {"provider": "p2p", "resolution": ["2160p"]},
                          ["1080p", "720p"])

    assert len(streams) == 1
    assert "2 results hidden by your filters (resolution)" in streams[0]["title"]
    assert streams[0]["externalUrl"].endswith("/configure")
    assert "FILTERED OUT: resolution 2" in caplog.text


def test_no_notice_when_something_is_left(monkeypatch):
    streams = _stream(monkeypatch, {"provider": "p2p", "resolution": ["1080p"]},
                      ["1080p", "720p"])

    assert len(streams) == 1
    assert "hidden" not in streams[0].get("title", "")


def test_no_notice_when_nothing_was_found(monkeypatch):
    assert _stream(monkeypatch, {"provider": "p2p"}, []) == []

