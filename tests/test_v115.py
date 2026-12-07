"""v1.1.5: TorBox never plays the wrong file; Subs folders are never the video."""

from contextlib import asynccontextmanager

import pytest

from app.debrid import torbox
from app.debrid.base import NoVideoFile
from app.season_packs import pick_episode_file, pick_main_file

PACK = [
    {"id": 0, "name": "Fringe S01-S05/Season 1/Fringe.S01E01.1080p.mkv", "size": 9},
    {"id": 1, "name": "Fringe S01-S05/Season 2/Fringe.S02E19.1080p.mkv", "size": 5},
    {"id": 2, "name": "Fringe S01-S05/Season 2/Fringe.S02E20.1080p.mkv", "size": 5},
]


def _fake_torbox(monkeypatch, fail_file_ids=()):
    requests = []

    class Response:
        def __init__(self, payload, ok=True):
            self.payload, self.ok = payload, ok

        def json(self):
            return self.payload

        def raise_for_status(self):
            if not self.ok:
                raise RuntimeError("TorBox said no")

    class Client:
        async def get(self, url, headers=None, params=None):
            if url.endswith("/mylist"):
                return Response({"data": {"id": 1, "files": PACK}})
            requests.append(params.get("file_id"))
            if params.get("file_id") in fail_file_ids:
                return Response({}, ok=False)
            return Response({"data": f"https://cdn/{params.get('file_id', 'whole')}"})

    @asynccontextmanager
    async def session(**kwargs):
        yield Client()

    monkeypatch.setattr(torbox, "http_session", session)
    return requests


async def test_episode_link_requests_that_file(monkeypatch):
    requests = _fake_torbox(monkeypatch)
    resolved = await torbox.TorBoxClient("k").get_episode_playback_link("1", 2, 20)
    assert resolved.playback_url == "https://cdn/2"
    assert requests == [2]


async def test_failed_file_request_does_not_fall_back_to_first_file(monkeypatch):
    requests = _fake_torbox(monkeypatch, fail_file_ids={2})
    with pytest.raises(RuntimeError):
        await torbox.TorBoxClient("k").get_episode_playback_link("1", 2, 20)
    # No whole-torrent request (which TorBox answers with S01E01).
    assert requests == [2]


async def test_out_of_range_file_index_raises(monkeypatch):
    _fake_torbox(monkeypatch)
    with pytest.raises(IndexError):
        await torbox.TorBoxClient("k").get_playback_link("1", file_index=7)


async def test_no_file_index_still_falls_back(monkeypatch):
    requests = _fake_torbox(monkeypatch, fail_file_ids={0})
    resolved = await torbox.TorBoxClient("k").get_playback_link("1")
    assert resolved.playback_url == "https://cdn/whole"
    assert requests == [0, None]


def test_main_file_skips_subs_folder():
    files = [
        ("Dune Part Three (2026) [YTS.MX]/Subs/Video.mkv", 900),
        ("Dune Part Three (2026) [YTS.MX]/Dune.Part.Three.2026.1080p.mp4", 800),
    ]
    assert pick_main_file(files) == 1


def test_main_file_none_when_only_video_is_in_subs():
    assert pick_main_file([("Movie/Subtitles/Video.mkv", 9), ("Movie/readme.txt", 1)]) is None


async def test_fake_with_only_subs_video_is_refused(monkeypatch):
    client = torbox.TorBoxClient("k")

    async def list_files(_):
        return [{"id": 0, "name": "Dune [YTS.MX]/Subs/Video.mkv"}, {"id": 1, "name": "Dune [YTS.MX]/www.YTS.MX.jpg"}]

    monkeypatch.setattr(client, "list_files", list_files)
    with pytest.raises(NoVideoFile):
        await client.get_main_playback_link("1")


def test_episode_file_skips_subs_folder():
    files = [("Show/Subs/Show.S01E02.mkv", 9), ("Show/Show.S01E02.mkv", 5)]
    assert pick_episode_file(files, 1, 2) == 1


def test_subs_in_a_release_name_is_not_a_folder_rule():
    # "Subs" inside a folder name (not the whole folder name) is fine.
    files = [("Movie.2020.1080p.Eng.Subs/Movie.2020.1080p.mkv", 9)]
    assert pick_main_file(files) == 0
