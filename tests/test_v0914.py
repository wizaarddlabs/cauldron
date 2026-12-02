"""v0.9.14: movie playback plays the main video, not the first file listed."""

from app.debrid.base import DebridClient
from app.season_packs import pick_main_file


def test_main_file_skips_text_and_samples_and_takes_the_largest():
    files = [
        ("PSArips.com.txt", 120),
        ("Movie.2026.1080p/Sample/movie-sample.mkv", 50_000_000),
        ("Movie.2026.1080p/Movie.2026.1080p.mkv", 4_000_000_000),
        ("Movie.2026.1080p/cover.jpg", 300_000),
    ]
    assert pick_main_file(files) == 2


def test_main_file_is_none_without_videos():
    assert pick_main_file([("readme.txt", 10), ("info.nfo", 20)]) is None


async def test_main_playback_link_passes_the_video_index():
    calls = []

    class Fake(DebridClient):
        async def check_cache(self, hashes): ...
        async def add_magnet(self, magnet): ...
        async def list_files(self, torrent_id): ...

        async def playable_files(self, torrent_id):
            return [("PSArips.com.txt", 100), ("Film.mkv", 2_000_000_000)]

        async def get_playback_link(self, torrent_id, file_index=None):
            calls.append(file_index)
            return file_index

    assert await Fake.__new__(Fake).get_main_playback_link("t") == 1
    assert calls == [1]


async def test_main_playback_link_retries_when_files_cant_be_listed_yet():
    # TorBox answers 404 for a torrent it just created: the playback loop
    # must retry rather than fall back to the first file (a .md5).
    import pytest
    class Fake(DebridClient):
        async def check_cache(self, hashes): ...
        async def add_magnet(self, magnet): ...
        async def list_files(self, torrent_id): ...

        async def playable_files(self, torrent_id):
            raise RuntimeError("not ready")

        async def get_playback_link(self, torrent_id, file_index=None):
            return file_index

    with pytest.raises(RuntimeError):
        await Fake.__new__(Fake).get_main_playback_link("t")


def test_title_missing_from_cinemeta_returns_no_streams(monkeypatch):
    from fastapi import HTTPException
    from fastapi.testclient import TestClient

    from app import rate_limit
    from app.api import stremio
    from app.main import app

    async def no_title(type_, id_):
        raise HTTPException(status_code=404, detail="Could not resolve title")

    monkeypatch.setattr(stremio, "load_config", lambda config: {"provider": "p2p"})
    monkeypatch.setattr(stremio, "resolve_media", no_title)
    monkeypatch.setattr(rate_limit.get_settings(), "rate_limit_per_minute", 0)
    monkeypatch.setattr(rate_limit.get_settings(), "rate_limit_per_ip_per_minute", 0)

    response = TestClient(app).get(f"/{'f' * 32}/stream/series/tt26255050:1:1.json")

    assert response.status_code == 200
    assert response.json()["streams"] == []


def test_tpb_sends_one_query_per_search():
    from app.scrapers.public.tpb import _tpb_queries

    assert _tpb_queries(["The Resident", "The Resident S06E10", "The Resident Season 6 Episode 10"]) == [
        "The Resident S06E10"
    ]
    assert _tpb_queries(["Hexed"]) == ["Hexed"]
    assert _tpb_queries([]) == []
