"""v1.1.2: playback stops waiting on torrents that are still downloading."""

from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from app import stats
from app.api import stremio
from app.debrid import realdebrid, torbox
from app.debrid.base import DebridClient
from app.main import app
from app.models import ResolveResponse
from tests.test_season_packs import CONFIG_ID


class _Response:
    def __init__(self, payload):
        self.payload, self.status_code = payload, 200

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass


def _fake_http(monkeypatch, module, payload):
    class Client:
        async def get(self, url, headers=None, params=None):
            return _Response(payload)

    @asynccontextmanager
    async def session(**kwargs):
        yield Client()

    monkeypatch.setattr(module, "http_session", session)


async def test_torbox_null_files_are_an_empty_list(monkeypatch):
    _fake_http(monkeypatch, torbox, {"data": {"id": 1, "files": None}})
    assert await torbox.TorBoxClient("k").list_files("1") == []


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        ({"download_state": "downloading", "progress": 0.372, "download_finished": False},
         "downloading (37%)"),
        ({"download_state": "metaDL", "download_finished": False}, "metaDL"),
        ({"download_state": "cached", "progress": 1, "download_finished": True}, None),
        ({"download_state": "completed", "download_present": True}, None),
    ],
)
async def test_torbox_download_status(monkeypatch, item, expected):
    _fake_http(monkeypatch, torbox, {"data": [item]})
    assert await torbox.TorBoxClient("k").download_status("1") == expected


@pytest.mark.parametrize(
    ("info", "expected"),
    [
        ({"status": "downloading", "progress": 12}, "downloading (12%)"),
        ({"status": "queued", "progress": 0}, "queued (0%)"),
        ({"status": "downloaded", "progress": 100}, None),
    ],
)
async def test_realdebrid_download_status(monkeypatch, info, expected):
    _fake_http(monkeypatch, realdebrid, info)
    assert await realdebrid.RealDebridClient("k").download_status("1") == expected


def _client(monkeypatch, *, files_after, status):
    calls = {"files": 0}

    class Client(DebridClient):
        provider_name = "torbox"

        async def check_cache(self, hashes):
            return {}

        async def find_existing(self, info_hash):
            return "164"

        async def add_magnet(self, magnet):
            raise AssertionError("reused, not added")

        async def list_files(self, torrent_id):
            calls["files"] += 1
            if calls["files"] > files_after:
                return [{"id": 0, "name": "Movie.2024.1080p.mkv", "size": 9}]
            return []

        async def download_status(self, torrent_id):
            if isinstance(status, Exception):
                raise status
            return status

        async def get_playback_link(self, torrent_id, file_index=None):
            return ResolveResponse(playback_url="https://cdn/x.mkv", provider="torbox")

    async def no_sleep(_):
        pass

    monkeypatch.setattr(stremio.asyncio, "sleep", no_sleep)
    monkeypatch.setattr(stremio, "load_config", lambda _: {"provider": "torbox", "api_key": "k"})
    monkeypatch.setattr(stremio, "get_debrid_client", lambda *a, **k: Client("k"))
    return calls


def test_downloading_torrent_is_reported_early(monkeypatch):
    calls = _client(monkeypatch, files_after=99, status="downloading (37%)")

    response = TestClient(app).get(f"/{CONFIG_ID}/playback/torbox/{'c' * 40}", follow_redirects=False)

    assert response.status_code == 503
    assert "downloading (37%)" in response.text
    assert calls["files"] == 3  # not all 15 attempts
    assert stats.playbacks["torbox"]["downloading"] == 1


def test_torrent_that_becomes_ready_still_plays(monkeypatch):
    # Status unknown: keep polling until the files show up.
    _client(monkeypatch, files_after=5, status=None)

    response = TestClient(app).get(f"/{CONFIG_ID}/playback/torbox/{'d' * 40}", follow_redirects=False)

    assert response.status_code == 302


def test_download_status_errors_keep_polling(monkeypatch):
    calls = _client(monkeypatch, files_after=4, status=RuntimeError("api down"))
    response = TestClient(app).get(f"/{CONFIG_ID}/playback/torbox/{'e' * 40}", follow_redirects=False)

    assert response.status_code == 302
    assert calls["files"] == 5
