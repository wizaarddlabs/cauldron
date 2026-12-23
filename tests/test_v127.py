from fastapi.testclient import TestClient

from app.api import stremio
from app.main import app
from app.models import TorrentResult

CONFIG_ID = "0123456789abcdef0123456789abcdef"


def _patch(monkeypatch, seen):
    async def fake_resolve_media(type_, id_):
        seen.append((type_, id_))
        return {
            "type": type_,
            "imdb_id": "tt0452046",
            "title": "Criminal Minds",
            "year": None,
            "aliases": [],
            "season": 2,
            "episode": 8,
        }

    async def fake_search_all(*args, **kwargs):
        return [
            TorrentResult(
                title=f"Criminal Minds S02E0{n} 1080p WEB",
                info_hash=str(n) * 40,
                magnet="magnet:?",
                source="eztv",
                seeders=10,
            )
            for n in (7, 8, 9)
        ]

    monkeypatch.setattr(stremio, "load_config", lambda config_id: {})
    monkeypatch.setattr(stremio, "resolve_media", fake_resolve_media)
    monkeypatch.setattr(stremio, "search_all", fake_search_all)


def test_anime_type_with_imdb_id_is_searched_as_series_episode(monkeypatch):
    seen = []
    _patch(monkeypatch, seen)

    response = TestClient(app).get(f"/{CONFIG_ID}/stream/anime/tt0452046%3A2%3A8.json")

    assert response.status_code == 200
    assert seen == [("series", "tt0452046:2:8")]
    assert [s["infoHash"] for s in response.json()["streams"]] == ["8" * 40]


def test_kitsu_ids_still_use_the_anime_path(monkeypatch):
    called = []

    async def fake_resolve_kitsu(id_):
        called.append(id_)
        return {
            "type": "anime",
            "imdb_id": None,
            "title": "Some Anime",
            "year": None,
            "aliases": [],
            "season": 1,
            "episode": 1,
        }

    async def no_resolve_media(*args):
        raise AssertionError("resolve_media must not be called for kitsu IDs")

    async def fake_search_all(*args, **kwargs):
        return []

    monkeypatch.setattr(stremio, "load_config", lambda config_id: {})
    monkeypatch.setattr(stremio.anime, "resolve_kitsu", fake_resolve_kitsu)
    monkeypatch.setattr(stremio, "resolve_media", no_resolve_media)
    monkeypatch.setattr(stremio, "search_all", fake_search_all)

    response = TestClient(app).get(f"/{CONFIG_ID}/stream/anime/kitsu%3A1%3A1.json")

    assert response.status_code == 200
    assert called == ["kitsu:1:1"]
