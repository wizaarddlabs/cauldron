"""Account-based cache status, torrent reuse and nested pack folders."""

import httpx
import pytest
from fastapi.testclient import TestClient

from app import http_client
from app.api import stremio
from app.debrid.alldebrid import AllDebridClient, _flatten
from app.debrid.premiumize import PremiumizeClient
from app.debrid.realdebrid import RealDebridClient
from app.debrid.torbox import TorBoxClient
from app.main import app
from app.models import CacheStatus, DebridProvider, ResolveResponse, TorrentResult

CONFIG_ID = "0123456789abcdef0123456789abcdef"
READY, BUSY, OTHER = "a" * 40, "b" * 40, "c" * 40


@pytest.fixture
def fake_http(monkeypatch):
    """Route the shared HTTP client to ``routes[path_suffix] -> Response``."""

    routes: dict = {}
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.url.path)
        for suffix, response in routes.items():
            if request.url.path.endswith(suffix):
                return response(request) if callable(response) else response
        return httpx.Response(404)

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    yield routes, seen
    monkeypatch.setattr(http_client, "_client", None)


# ---------------------------------------------------------
# REAL-DEBRID
# ---------------------------------------------------------

RD_LIBRARY = [
    {"id": "T1", "hash": READY.upper(), "status": "downloaded"},
    {"id": "T2", "hash": BUSY, "status": "downloading"},
    {"id": "T3", "hash": OTHER, "status": "magnet_error"},
]


async def test_realdebrid_cache_comes_from_the_account_library(fake_http):
    routes, seen = fake_http
    routes["/torrents"] = httpx.Response(200, json=RD_LIBRARY)

    status = await RealDebridClient("k").check_cache([READY, BUSY, OTHER, "d" * 40])

    assert status == {
        READY: CacheStatus.CACHED,
        BUSY: CacheStatus.UNKNOWN,
        OTHER: CacheStatus.UNKNOWN,
        "d" * 40: CacheStatus.UNKNOWN,
    }
    # One library request; the disabled instantAvailability endpoint is gone.
    assert len(seen) == 1
    assert not any("instantAvailability" in path for path in seen)


@pytest.mark.parametrize("response", [httpx.Response(204), httpx.Response(503)])
async def test_realdebrid_empty_or_failing_library_means_unknown(fake_http, response):
    routes, _ = fake_http
    routes["/torrents"] = response

    assert await RealDebridClient("k").check_cache([READY]) == {READY: CacheStatus.UNKNOWN}


async def test_realdebrid_reuses_usable_account_torrents(fake_http):
    routes, _ = fake_http
    routes["/torrents"] = httpx.Response(200, json=RD_LIBRARY)
    client = RealDebridClient("k")

    assert await client.find_existing(READY) == "T1"
    assert await client.find_existing(BUSY) == "T2"
    assert await client.find_existing(OTHER) is None  # errored: add it afresh
    assert await client.find_existing("d" * 40) is None


# ---------------------------------------------------------
# ALLDEBRID
# ---------------------------------------------------------

AD_MAGNETS = {
    "status": "success",
    "data": {
        "magnets": [
            {"id": 11, "hash": READY, "statusCode": 4},
            {"id": 12, "hash": BUSY, "statusCode": 1},
            {"id": 13, "hash": OTHER, "statusCode": 7},
        ]
    },
}


async def test_alldebrid_cache_and_reuse_come_from_account_magnets(fake_http):
    routes, _ = fake_http
    routes["/magnet/status"] = httpx.Response(200, json=AD_MAGNETS)
    client = AllDebridClient("k")

    assert await client.check_cache([READY, BUSY]) == {
        READY: CacheStatus.CACHED,
        BUSY: CacheStatus.UNKNOWN,
    }
    assert await client.find_existing(READY) == "11"
    assert await client.find_existing(BUSY) == "12"
    assert await client.find_existing(OTHER) is None


def test_alldebrid_file_tree_is_flattened_with_paths():
    tree = [
        {"n": "Show S03", "e": [
            {"n": "Season 3", "e": [
                {"n": "Show.S03E01.mkv", "s": 10, "l": "https://ad/1"},
                {"n": "Show.S03E02.mkv", "s": 11, "l": "https://ad/2"},
            ]},
            {"n": "readme.txt", "s": 1, "l": "https://ad/r"},
        ]},
    ]

    assert _flatten(tree) == [
        {"name": "Show S03/Season 3/Show.S03E01.mkv", "link": "https://ad/1", "size": 10},
        {"name": "Show S03/Season 3/Show.S03E02.mkv", "link": "https://ad/2", "size": 11},
        {"name": "Show S03/readme.txt", "link": "https://ad/r", "size": 1},
    ]


async def test_alldebrid_plays_episode_from_nested_pack(fake_http, monkeypatch):
    routes, _ = fake_http
    routes["/magnet/status"] = httpx.Response(200, json={
        "status": "success",
        "data": {"magnets": {"id": 11, "files": [
            {"n": "Show S03", "e": [
                {"n": "Show.S03E01.mkv", "s": 10, "l": "https://ad/1"},
                {"n": "Show.S03E02.mkv", "s": 11, "l": "https://ad/2"},
            ]},
        ]}},
    })
    unlocked = []

    def unlock(request):
        unlocked.append(request.url.params["link"])
        return httpx.Response(200, json={"data": {"link": "https://cdn/e2.mkv", "filename": "e2"}})

    routes["/link/unlock"] = unlock

    resolved = await AllDebridClient("k").get_episode_playback_link("11", 3, 2)

    assert unlocked == ["https://ad/2"]
    assert resolved.playback_url == "https://cdn/e2.mkv"


# ---------------------------------------------------------
# TORBOX / PREMIUMIZE
# ---------------------------------------------------------


async def test_torbox_reuses_account_torrents(fake_http):
    routes, _ = fake_http
    routes["/torrents/mylist"] = httpx.Response(200, json={"data": [
        {"id": 5, "hash": READY, "download_state": "cached"},
        {"id": 6, "hash": OTHER, "download_state": "error"},
    ]})
    client = TorBoxClient("k")

    assert await client.find_existing(READY.upper()) == "5"
    assert await client.find_existing(OTHER) is None


async def test_premiumize_finds_episode_in_subfolders(monkeypatch):
    client = PremiumizeClient("k")

    async def transfer(_):
        return {"status": "finished", "folder_id": "root"}

    folders = {
        "root": [
            {"type": "folder", "id": "s3", "name": "Season 3"},
            {"type": "file", "name": "Show.nfo", "link": "https://pm/nfo"},
        ],
        "s3": [
            {"type": "file", "name": "Show.S03E01.mkv", "link": "https://pm/1", "size": 5},
            {"type": "file", "name": "Show.S03E02.mkv", "link": "https://pm/2", "size": 5},
        ],
    }

    async def list_folder(folder_id):
        return folders[folder_id]

    monkeypatch.setattr(client, "_get_transfer_status", transfer)
    monkeypatch.setattr(client, "_list_folder", list_folder)

    assert [name for name, _ in await client.playable_files("t")] == [
        "Season 3/Show.S03E01.mkv",
        "Season 3/Show.S03E02.mkv",
        "Show.nfo",
    ]
    assert (await client.get_episode_playback_link("t", 3, 2)).playback_url == "https://pm/2"


# ---------------------------------------------------------
# STREAM ENDPOINT: CACHED ONLY
# ---------------------------------------------------------


def test_cached_only_keeps_unknown_and_drops_known_uncached(monkeypatch):
    async def resolve(type_, id_):
        return {"type": "movie", "imdb_id": "tt1", "title": "Movie", "year": 2024,
                "aliases": [], "season": None, "episode": None}

    async def search_all(*args, **kwargs):
        return [
            TorrentResult(title=f"Movie 2024 {q}", info_hash=h, magnet="magnet:?", source="tpb")
            for q, h in (("1080p", READY), ("720p", BUSY), ("2160p", OTHER))
        ]

    class Client:
        async def check_cache(self, hashes):
            return {READY: CacheStatus.CACHED, BUSY: CacheStatus.UNKNOWN, OTHER: CacheStatus.NOT_CACHED}

    monkeypatch.setattr(stremio, "load_config",
                        lambda _: {"provider": "realdebrid", "api_key": "k", "cached_only": True})
    monkeypatch.setattr(stremio, "resolve_media", resolve)
    monkeypatch.setattr(stremio, "search_all", search_all)
    monkeypatch.setattr(stremio, "get_debrid_client", lambda *a: Client())

    urls = [s["url"] for s in TestClient(app).get(f"/{CONFIG_ID}/stream/movie/tt1.json").json()["streams"]]

    assert any(u.endswith(READY) for u in urls)
    assert any(u.endswith(BUSY) for u in urls)        # unknown: kept
    assert not any(u.endswith(OTHER) for u in urls)   # known uncached: dropped


# ---------------------------------------------------------
# PLAYBACK: REUSE
# ---------------------------------------------------------


@pytest.mark.parametrize(
    ("existing", "added", "info_hash"),
    [
        ("T1", [], "1" * 40),                    # in the account: reused
        (None, ["magnet"], "2" * 40),            # not there: added
        (RuntimeError, ["magnet"], "3" * 40),    # lookup failed: added anyway
    ],
)
def test_playback_reuses_existing_torrent(monkeypatch, existing, added, info_hash):
    adds, played = [], []

    class Client:
        async def find_existing(self, info_hash):
            if existing is RuntimeError:
                raise RuntimeError("library down")
            return existing

        async def add_magnet(self, magnet):
            adds.append("magnet")
            return "NEW"

        async def get_playback_link(self, torrent_id, file_index=None):
            played.append(torrent_id)
            return ResolveResponse(playback_url="https://cdn/x.mkv", provider=DebridProvider.REAL_DEBRID)

    monkeypatch.setattr(stremio, "load_config", lambda _: {"provider": "realdebrid", "api_key": "k"})
    monkeypatch.setattr(stremio, "get_debrid_client", lambda *a: Client())

    response = TestClient(app, follow_redirects=False).get(
        f"/{CONFIG_ID}/playback/realdebrid/{info_hash}"
    )

    assert response.status_code == 302
    assert adds == added
    assert played == ["T1" if existing == "T1" else "NEW"]
