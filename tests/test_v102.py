"""v1.0.2: multi-episode releases play the requested episode's file."""

import pytest
from fastapi.testclient import TestClient

from app.api import stremio
from app.filtering.episodes import is_multi_episode, title_matches_episode
from app.main import app
from app.models import TorrentResult
from tests.test_season_packs import CONFIG_ID


@pytest.mark.parametrize(
    ("title", "season", "episodes"),
    [
        ("Tulsa.King.S02E01-E10.1080p.WEB", 2, range(1, 11)),
        ("Tulsa King S02E01-10 1080p", 2, range(1, 11)),
        ("Show S01E01 to E09 720p", 1, range(1, 10)),
        ("Tulsa.King.S01E08E09.1080p", 1, [8, 9]),
        ("Tulsa.King.S02E01.1080p", 2, [1]),
        ("Show.S01E05-720p.WEB", 1, [5]),
    ],
)
def test_episode_ranges_match_every_episode_they_cover(title, season, episodes):
    assert [e for e in range(1, 15) if title_matches_episode(title, season, e)] == list(episodes)


@pytest.mark.parametrize(
    ("title", "multi"),
    [
        ("Tulsa.King.S02E01-E10.1080p", True),
        ("Tulsa.King.S01E08E09.1080p", True),
        ("Tulsa.King.S02E01.1080p", False),
        ("Show.S01E05-720p.WEB", False),
        ("Show.S01E05 - 1080p", False),
        ("Show.S01.1080p", False),
    ],
)
def test_is_multi_episode(title, multi):
    assert is_multi_episode(title) is multi


def _stream_urls(monkeypatch, provider, titles):
    async def search_all(*args, **kwargs):
        return [
            TorrentResult(title=t, info_hash=h * 40, magnet="magnet:?", source="tpb", seeders=5)
            for t, h in titles
        ]

    async def resolve(type_, id_):
        return {
            "type": "series", "imdb_id": "tt1", "title": "Tulsa King", "year": None,
            "aliases": [], "season": 2, "episode": 1,
        }

    class Client:
        async def check_cache(self, hashes):
            return {}

    monkeypatch.setattr(stremio, "load_config", lambda _: {"provider": provider, "api_key": "k"})
    monkeypatch.setattr(stremio, "resolve_media", resolve)
    monkeypatch.setattr(stremio, "search_all", search_all)
    monkeypatch.setattr(stremio, "get_debrid_client", lambda *a: Client())

    streams = TestClient(app).get(f"/{CONFIG_ID}/stream/series/tt1:2:1.json").json()["streams"]
    return [s.get("url") or s.get("infoHash") for s in streams]


def test_multi_episode_release_plays_the_requested_episode(monkeypatch):
    urls = _stream_urls(
        monkeypatch,
        "realdebrid",
        [("Tulsa.King.S02E01-E10.1080p", "a"), ("Tulsa.King.S02E01.1080p", "b")],
    )

    assert any(u.endswith(f"{'a' * 40}?season=2&episode=1") for u in urls)
    assert any(u.endswith("b" * 40) for u in urls)


def test_p2p_skips_multi_episode_releases(monkeypatch):
    urls = _stream_urls(
        monkeypatch,
        "p2p",
        [("Tulsa.King.S02E01-E10.1080p", "a"), ("Tulsa.King.S02E01.1080p", "b")],
    )

    assert urls == ["b" * 40]
