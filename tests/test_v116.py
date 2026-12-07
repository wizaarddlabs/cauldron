"""v1.1.6: a pack listed under one episode's file name plays that episode."""

import pytest

from app.api.stream_format import build_stream
from app.debrid.base import EpisodeNotInPack
from app.debrid.torbox import TorBoxClient
from app.models import DebridProvider, ResolveResponse, TorrentResult

HASH = "a" * 40

# What Comet returns: the complete-series pack's hash, titled with the file.
COMET_RESULT = TorrentResult(
    title="Fringe.S02E20.1080p.Bluray.x265-HiQVE.mkv",
    info_hash=HASH,
    magnet=f"magnet:?xt=urn:btih:{HASH}",
    source="comet",
)

PACK_FILES = [
    {"id": 86, "name": "Fringe.S01-S05.COMPLETE.SERIES/Fringe.S01/Fringe.S01E01.1080p.mkv", "size": 3_000},
    {"id": 120, "name": "Fringe.S01-S05.COMPLETE.SERIES/Fringe.S02/Fringe.S02E20.1080p.mkv", "size": 1_160},
]


def test_episode_named_stream_carries_the_episode():
    stream = build_stream(
        COMET_RESULT,
        cache_status_map={},
        has_debrid=True,
        base_url="https://c",
        config="cfg",
        provider="torbox",
        play_episode=(2, 20),
    )
    assert stream["url"].endswith(f"{HASH}?season=2&episode=20")
    # Not labelled as a pack, nor binge-grouped as one.
    assert "Pack" not in stream["name"]
    assert "-pack-" not in stream["behaviorHints"]["bingeGroup"]


def _client(monkeypatch, files):
    client = TorBoxClient("k")
    picked = []

    async def list_files(_):
        return files

    async def get_playback_link(torrent_id, file_index=None):
        picked.append(files[file_index]["name"])
        return ResolveResponse(playback_url="https://cdn/x", provider=DebridProvider.TORBOX)

    monkeypatch.setattr(client, "list_files", list_files)
    monkeypatch.setattr(client, "get_playback_link", get_playback_link)
    return client, picked


async def test_pack_behind_episode_name_plays_that_episode(monkeypatch):
    client, picked = _client(monkeypatch, PACK_FILES)
    await client.get_episode_playback_link("t", 2, 20)
    assert picked == [PACK_FILES[1]["name"]]


async def test_single_unnamed_video_plays(monkeypatch):
    files = [{"id": 0, "name": "Show.S01E02/video.mkv", "size": 9}, {"id": 1, "name": "Show.S01E02/info.nfo"}]
    client, picked = _client(monkeypatch, files)
    await client.get_episode_playback_link("t", 1, 2)
    assert picked == ["Show.S01E02/video.mkv"]


async def test_single_video_of_another_episode_is_refused(monkeypatch):
    client, picked = _client(monkeypatch, [{"id": 0, "name": "Show.S01E01.mkv", "size": 9}])
    with pytest.raises(EpisodeNotInPack):
        await client.get_episode_playback_link("t", 1, 2)
    assert picked == []
