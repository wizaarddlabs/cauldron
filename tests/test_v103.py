"""v1.0.3: torrents found to hold no video are hidden from results."""

from fastapi.testclient import TestClient

from app import blocklist
from app.api import stremio
from app.debrid.base import DebridClient
from app.main import app
from app.models import TorrentResult
from tests.test_season_packs import CONFIG_ID

FAKE = TorrentResult(
    title="Movie (2026) 1080p AMZN WEB-DL", info_hash="A" * 40, magnet="magnet:?", source="x"
)
REAL = TorrentResult(title="Movie 2026 1080p WEB", info_hash="b" * 40, magnet="magnet:?", source="x")


def test_blocked_hashes_survive_a_restart():
    blocklist.add("A" * 40, "no video")
    blocklist.reset()

    assert blocklist.is_blocked("a" * 40)
    assert not blocklist.is_blocked("b" * 40)


def _setup(monkeypatch, files):
    async def search_all(*args, **kwargs):
        return [FAKE, REAL]

    async def resolve(type_, id_):
        return {
            "type": "movie", "imdb_id": "tt1", "title": "Movie", "year": 2026,
            "aliases": [], "season": None, "episode": None,
        }

    class Client(DebridClient):
        provider_name = "torbox"

        async def check_cache(self, hashes):
            return {}

        async def find_existing(self, info_hash):
            return None

        async def add_magnet(self, magnet):
            return "1"

        async def list_files(self, torrent_id):
            return files

        async def get_playback_link(self, torrent_id, file_index=None):
            raise AssertionError("a fake must never be played")

    monkeypatch.setattr(stremio, "load_config", lambda _: {"provider": "torbox", "api_key": "k"})
    monkeypatch.setattr(stremio, "resolve_media", resolve)
    monkeypatch.setattr(stremio, "search_all", search_all)
    monkeypatch.setattr(stremio, "get_debrid_client", lambda *a, **k: Client("k"))


def _stream_hashes(client):
    streams = client.get(f"/{CONFIG_ID}/stream/movie/tt1.json").json()["streams"]
    return {s["url"].rsplit("/", 1)[-1] for s in streams}


def test_refused_playback_hides_the_torrent_from_results(monkeypatch):
    _setup(monkeypatch, [{"path": "Movie (2026) 1080p AMZN WEB-DL.exe", "bytes": 5}])
    client = TestClient(app)

    assert _stream_hashes(client) == {"a" * 40, "b" * 40}

    response = client.get(f"/{CONFIG_ID}/playback/torbox/{'a' * 40}", follow_redirects=False)
    assert response.status_code == 404

    assert _stream_hashes(client) == {"b" * 40}
