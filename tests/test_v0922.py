"""v0.9.22: no search for episodes past the end of what Cinemeta lists."""

import pytest
from fastapi.testclient import TestClient

from app.api import stremio
from app.api.metadata import episode_exists
from app.main import app
from tests.test_season_packs import CONFIG_ID

VIDEOS = [{"season": 3, "episode": e} for e in range(1, 9)] + [
    {"season": 1, "number": e} for e in range(1, 7)
]


@pytest.mark.parametrize(
    ("season", "episode", "exists"),
    [
        (3, 8, True),
        (3, 18, True),     # longest season (8) + 10
        (3, 19, False),
        (3, 229, False),
        (13, 4, True),     # a season Cinemeta lacks (TMDB numbering) is fine
        (0, 99, True),     # specials are never ruled out
        (None, None, True),
    ],
)
def test_episode_exists(season, episode, exists):
    assert episode_exists(VIDEOS, season, episode) is exists


def test_long_seasons_double_the_limit():
    videos = [{"season": 1, "number": e} for e in range(1, 25)]
    assert episode_exists(videos, 1, 48) is True
    assert episode_exists(videos, 1, 49) is False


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


class _TorrinFake:
    """Records Torrin requests; answers addMagnet, selectFiles and info."""

    def __init__(self, select_status=204, info=None):
        self.posts = []
        self.select_status = select_status
        self.info = info or {"status": "magnet_conversion", "progress": 0, "files": []}

    def __call__(self, **kwargs):
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def post(self, url, headers=None, data=None):
        import httpx

        self.posts.append(url)
        request = httpx.Request("POST", url)
        if url.endswith("/addMagnet"):
            return httpx.Response(201, json={"id": "t1"}, request=request)
        return httpx.Response(self.select_status, request=request)

    async def get(self, url, headers=None):
        import httpx

        return httpx.Response(200, json=self.info, request=httpx.Request("GET", url))


@pytest.mark.parametrize("select_status", [204, 404])
async def test_torrin_add_selects_all_files(monkeypatch, select_status):
    from app.debrid import torrin

    fake = _TorrinFake(select_status=select_status)
    monkeypatch.setattr(torrin, "http_session", fake)

    assert await torrin.TorrinClient("k").add_magnet("magnet:?xt=urn:btih:" + "a" * 40) == "t1"
    assert fake.posts[-1].endswith("/rest/1.0/torrents/selectFiles/t1")


async def test_torrin_unlisted_files_report_status(monkeypatch):
    from app.debrid import torrin

    monkeypatch.setattr(torrin, "http_session", _TorrinFake())

    with pytest.raises(RuntimeError, match="Torrin status: magnet_conversion"):
        await torrin.TorrinClient("k").playable_files("t1")


async def test_torrin_files_with_none_selected_are_all_playable(monkeypatch):
    from app.debrid import torrin

    info = {
        "status": "downloaded",
        "files": [
            {"id": 1, "path": "/Movie.2026.1080p.mkv", "bytes": 900, "selected": 0},
            {"id": 2, "path": "/Movie.2026.nfo", "bytes": 1, "selected": 0},
        ],
    }
    monkeypatch.setattr(torrin, "http_session", _TorrinFake(info=info))

    files = await torrin.TorrinClient("k").playable_files("t1")

    assert [name for name, _ in files] == ["/Movie.2026.1080p.mkv", "/Movie.2026.nfo"]
