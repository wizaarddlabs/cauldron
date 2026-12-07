"""Season packs: detection, title filter, streams and episode playback."""

import pytest
from fastapi.testclient import TestClient

from app.api import stremio
from app.api.stream_format import build_stream
from app.debrid.base import EpisodeNotInPack
from app.debrid.premiumize import PremiumizeClient
from app.debrid.realdebrid import RealDebridClient
from app.debrid.torbox import TorBoxClient
from app.filtering.sorting import sort_torrents
from app.main import app
from app.models import DebridProvider, ResolveResponse, TorrentResult
from app.scrapers.title_matching import result_matches_request
from app.season_packs import ALL_SEASONS, pack_covers_season, pack_seasons, pick_episode_file

CONFIG_ID = "0123456789abcdef0123456789abcdef"
HASH = "c" * 40


def _result(title, source="tpb"):
    return TorrentResult(title=title, info_hash=HASH, magnet="magnet:?", source=source)


# ---------------------------------------------------------
# DETECTION
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("title", "seasons"),
    [
        ("The.Bear.S03.1080p.WEB.H264", {3}),
        ("The Bear Season 3 Complete 1080p", {3}),
        ("The.Bear.S01-S03.1080p", {1, 2, 3}),
        ("The.Bear.S01-03.1080p", {1, 2, 3}),
        ("Show Seasons 1 to 4 1080p", {1, 2, 3, 4}),
        ("Serie Saison 2 FRENCH 1080p", {2}),
        ("The Bear S03 FRENCH 1080p WEB", {3}),
        ("Show S02 10bit 1080p", {2}),
    ],
)
def test_pack_seasons(title, seasons):
    assert pack_seasons(title) == seasons


@pytest.mark.parametrize(
    "title",
    [
        "The.Bear.S03E01.1080p",
        "The Bear 3x01 1080p",
        "Dune.Part.Two.2024.1080p",
        "S1m0ne 2002 1080p",
        "Season of the Witch 2011 1080p",
    ],
)
def test_not_packs(title):
    assert pack_seasons(title) is None


def test_complete_series_covers_every_season():
    assert pack_seasons("Show Complete Series 1080p") is ALL_SEASONS
    assert pack_covers_season("Show Complete Series 1080p", 7)
    assert not pack_covers_season("The.Bear.S01-S02.1080p", 3)


# ---------------------------------------------------------
# EPISODE FILE SELECTION
# ---------------------------------------------------------

PACK_FILES = [
    ("The.Bear.S03/The.Bear.S03E01.1080p.mkv", 2_000),
    ("The.Bear.S03/Sample/the.bear.s03e05.sample.mkv", 50),
    ("The.Bear.S03/The.Bear.S03E05.1080p.nfo", 1),
    ("The.Bear.S03/The.Bear.S03E05.1080p.mkv", 2_100),
]


def test_picks_episode_file_skipping_samples_and_extras():
    assert pick_episode_file(PACK_FILES, 3, 5) == 3
    assert pick_episode_file(PACK_FILES, 3, 1) == 0
    assert pick_episode_file(PACK_FILES, 3, 9) is None


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        ([("Season 3/04 - Episode 4.mkv", 1), ("Season 3/05 - Episode 5.mkv", 1)], 1),
        ([("Show/Season 2/Show E05.mkv", 1), ("Show/Season 3/Show E05.mkv", 1)], 1),
        ([("Show.S03E04E05.mkv", 1)], 0),
        ([("Show.3x05.mkv", 1)], 0),
        ([("Show.S03E50.mkv", 1)], None),
    ],
)
def test_episode_file_names(files, expected):
    assert pick_episode_file(files, 3, 5) == expected


# ---------------------------------------------------------
# TITLE FILTER
# ---------------------------------------------------------


@pytest.mark.parametrize(
    "title",
    [
        "The.Bear.S03.1080p.WEB.H264-SuccessfulCrab",
        "The Bear Season 3 Complete 1080p",
        "The.Bear.S01-S03.1080p",
        "The Bear S03 FRENCH 1080p WEB",
    ],
)
def test_packs_for_the_season_pass_the_title_filter(title):
    assert result_matches_request(_result(title), "The Bear", "series", "3", "1")


@pytest.mark.parametrize(
    "title",
    [
        "The.Bear.S02.1080p",               # another season
        "The.Bear.Cub.S03.1080p",           # another show
        "The.Bear.S03E02.1080p",            # another episode
    ],
)
def test_other_packs_are_rejected(title):
    assert not result_matches_request(_result(title), "The Bear", "series", "3", "1")


@pytest.mark.parametrize(
    ("title", "query", "year", "accepted"),
    [
        ("Blade Runner 2049 2017 1080p", "Blade Runner", 1982, False),
        ("Halloween 1978 1080p BluRay", "Halloween", 2018, False),
        ("Blade Runner 1982 Final Cut 1080p", "Blade Runner", 1982, True),
        ("Blade.Runner.2049.2017.2160p", "Blade Runner 2049", 2017, True),
        ("Wonder.Woman.1984.2020.1080p", "Wonder Woman 1984", 2020, True),
        ("Wonder.Woman.2017.1080p", "Wonder Woman 1984", 2020, False),
        # Release years are sometimes one off the catalogue year.
        ("Movie 2023 1080p", "Movie", 2024, True),
    ],
)
def test_catalogue_year(title, query, year, accepted):
    assert result_matches_request(_result(title), query, "movie", None, None, year=year) is accepted


# ---------------------------------------------------------
# STREAMS
# ---------------------------------------------------------


def _stream(title, *, has_debrid=True, episode=(3, 5)):
    return build_stream(
        _result(title),
        cache_status_map={},
        has_debrid=has_debrid,
        base_url="https://addon.example",
        config=CONFIG_ID,
        provider="realdebrid",
        episode=episode,
    )


def test_pack_stream_plays_the_episode():
    stream = _stream("The.Bear.S03.1080p")

    assert stream["url"].endswith(f"/playback/realdebrid/{HASH}?season=3&episode=5")
    assert "📦 Pack" in stream["name"]
    assert "plays S03E05" in stream["title"]


def test_next_episode_stays_in_the_same_pack():
    pack = _stream("The.Bear.S03.1080p")
    episode = _stream("The.Bear.S03E05.1080p", episode=None)

    assert pack["behaviorHints"]["bingeGroup"] == f"cauldron-realdebrid-pack-{HASH}"
    assert episode["behaviorHints"]["bingeGroup"] == "cauldron-realdebrid"


def test_pack_has_no_p2p_stream():
    # Without a debrid file list Stremio would play an arbitrary file.
    assert _stream("The.Bear.S03.1080p", has_debrid=False) is None


def test_sorting_respects_allow_season_packs():
    torrents = [_result("The.Bear.S03.1080p"), _result("The.Bear.S03E05.1080p")]

    assert len(sort_torrents(torrents, allow_season_packs=True)) == 2
    assert [t.title for t in sort_torrents(torrents)] == ["The.Bear.S03E05.1080p"]


def _series_media(*_):
    async def resolve(type_, id_):
        return {
            "type": "series", "imdb_id": "tt1", "title": "The Bear", "year": None,
            "aliases": [], "season": "3", "episode": "5",
        }
    return resolve


@pytest.mark.parametrize("allow", [True, False])
def test_stream_endpoint_includes_packs_only_when_allowed(monkeypatch, allow):
    async def search_all(*args, **kwargs):
        return [
            TorrentResult(title="The.Bear.S03.1080p", info_hash="d" * 40, magnet="magnet:?", source="tpb"),
            TorrentResult(title="The.Bear.S03E05.1080p", info_hash="e" * 40, magnet="magnet:?", source="tpb"),
        ]

    class Client:
        async def check_cache(self, hashes):
            return {}

    monkeypatch.setattr(
        stremio,
        "load_config",
        lambda _: {"provider": "realdebrid", "api_key": "k", "allow_season_packs": allow},
    )
    monkeypatch.setattr(stremio, "resolve_media", _series_media())
    monkeypatch.setattr(stremio, "search_all", search_all)
    monkeypatch.setattr(stremio, "get_debrid_client", lambda *a: Client())

    streams = TestClient(app).get(f"/{CONFIG_ID}/stream/series/tt1:3:5.json").json()["streams"]
    urls = [s["url"] for s in streams]

    # Single-episode releases name the episode too (Comet lists pack files
    # under the episode's file name).
    assert any(u.endswith(f"{'e' * 40}?season=3&episode=5") for u in urls)
    assert any(u.endswith(f"{'d' * 40}?season=3&episode=5") for u in urls) is allow


# ---------------------------------------------------------
# PROVIDERS
# ---------------------------------------------------------


async def test_realdebrid_counts_selected_files_only(monkeypatch):
    client = RealDebridClient("k")

    async def list_files(_):
        return [
            {"id": 1, "path": "/The.Bear.S03E01.mkv", "bytes": 10, "selected": 1},
            {"id": 2, "path": "/readme.txt", "bytes": 1, "selected": 0},
            {"id": 3, "path": "/The.Bear.S03E05.mkv", "bytes": 10, "selected": 1},
        ]

    calls = []

    async def get_playback_link(torrent_id, file_index=None):
        calls.append(file_index)
        return ResolveResponse(playback_url="https://x", provider=DebridProvider.REAL_DEBRID)

    monkeypatch.setattr(client, "list_files", list_files)
    monkeypatch.setattr(client, "get_playback_link", get_playback_link)

    await client.get_episode_playback_link("t", 3, 5)

    # links[] has one entry per *selected* file, so S03E05 is links[1].
    assert calls == [1]


async def test_torbox_uses_list_order(monkeypatch):
    client = TorBoxClient("k")

    async def list_files(_):
        return [{"id": 7, "name": "Show/Show.S03E05.mkv", "size": 5}, {"id": 8, "name": "Show/Show.S03E06.mkv"}]

    calls = []

    async def get_playback_link(torrent_id, file_index=None):
        calls.append(file_index)
        return ResolveResponse(playback_url="https://x", provider=DebridProvider.TORBOX)

    monkeypatch.setattr(client, "list_files", list_files)
    monkeypatch.setattr(client, "get_playback_link", get_playback_link)

    await client.get_episode_playback_link("t", 3, 6)

    assert calls == [1]


async def test_premiumize_counts_streamable_folder_files(monkeypatch):
    client = PremiumizeClient("k")

    async def transfer(_):
        return {"status": "finished", "folder_id": "f"}

    async def folder(_):
        return [
            {"type": "folder", "name": "Extras"},
            {"type": "file", "name": "Show.S03E05.mkv", "link": "https://a", "size": 3},
            {"type": "file", "name": "Show.S03E06.mkv", "link": "https://b", "size": 3},
        ]

    monkeypatch.setattr(client, "_get_transfer_status", transfer)
    monkeypatch.setattr(client, "_list_folder", folder)

    resolved = await client.get_episode_playback_link("t", 3, 6)

    assert resolved.playback_url == "https://b"


async def test_episode_missing_from_pack(monkeypatch):
    client = TorBoxClient("k")

    async def list_files(_):
        return [{"id": 7, "name": "Show.S03E01.mkv"}]

    monkeypatch.setattr(client, "list_files", list_files)

    with pytest.raises(EpisodeNotInPack):
        await client.get_episode_playback_link("t", 3, 5)


def test_playback_endpoint_plays_episode_and_404s_when_missing(monkeypatch):
    seen = []

    class Client:
        async def add_magnet(self, magnet):
            return "t"

        async def get_episode_playback_link(self, torrent_id, season, episode):
            seen.append((season, episode))
            if episode == 9:
                raise EpisodeNotInPack("S03E09 is not in this torrent's 10 files")
            return ResolveResponse(playback_url="https://cdn.example/e5.mkv", provider=DebridProvider.REAL_DEBRID)

    monkeypatch.setattr(stremio, "load_config", lambda _: {"provider": "realdebrid", "api_key": "k"})
    monkeypatch.setattr(stremio, "get_debrid_client", lambda *a: Client())

    client = TestClient(app, follow_redirects=False)

    ok = client.get(f"/{CONFIG_ID}/playback/realdebrid/{'f' * 40}?season=3&episode=5")
    assert ok.status_code == 302
    assert ok.headers["location"] == "https://cdn.example/e5.mkv"

    missing = client.get(f"/{CONFIG_ID}/playback/realdebrid/{'f' * 40}?season=3&episode=9")
    assert missing.status_code == 404
    assert "not found in this season pack" in missing.json()["detail"]

    assert seen == [(3, 5), (3, 9)]

    assert client.get(f"/{CONFIG_ID}/playback/{'f' * 40}?season=x&episode=1").status_code == 400
