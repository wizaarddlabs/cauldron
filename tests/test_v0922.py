"""v0.9.22: no search for episodes past the end of what Cinemeta lists."""

import pytest
from fastapi.testclient import TestClient

from app.api import stremio
from app.api.metadata import episode_exists
from app.main import app
from tests.test_season_packs import CONFIG_ID

VIDEOS = [{"season": 3, "episode": e} for e in range(1, 9)] + [
    {"season": 1, "number": e} for e in range(1, 11)
]


@pytest.mark.parametrize(
    ("season", "episode", "exists"),
    [
        (3, 8, True),
        (3, 11, True),     # within the margin: Cinemeta may lag a new episode
        (3, 12, False),
        (3, 229, False),
        (1, 10, True),     # episode counted from "number"
        (4, 1, True),      # next season, not listed yet
        (4, 13, True),
        (4, 229, False),   # ...but not longer than any season so far
        (6, 1, False),
        (0, 99, True),     # specials are never ruled out
        (None, None, True),
    ],
)
def test_episode_exists(season, episode, exists):
    assert episode_exists(VIDEOS, season, episode) is exists


@pytest.mark.parametrize("videos", [None, [], [{"title": "no numbers"}]])
def test_missing_episode_data_never_blocks(videos):
    assert episode_exists(videos, 3, 229) is True


def test_stream_endpoint_skips_search_for_missing_episode(monkeypatch):
    async def resolve(type_, id_):
        return {
            "type": "series", "imdb_id": "tt1", "title": "Show", "year": None,
            "aliases": [], "season": 3, "episode": 229, "exists": False,
        }

    async def search_all(*args, **kwargs):
        raise AssertionError("searched for an episode that does not exist")

    monkeypatch.setattr(
        stremio, "load_config", lambda _: {"provider": "realdebrid", "api_key": "k"}
    )
    monkeypatch.setattr(stremio, "resolve_media", resolve)
    monkeypatch.setattr(stremio, "search_all", search_all)

    response = TestClient(app).get(f"/{CONFIG_ID}/stream/series/tt1:3:229.json")

    assert response.status_code == 200
    assert response.json() == {"streams": []}
