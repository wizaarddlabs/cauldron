"""v1.1.8: P2P streams list peer sources in Stremio's format."""

from app.api.stream_format import build_stream, stremio_sources
from app.models import TorrentResult

HASH = "b" * 40


def test_sources_are_dht_and_trackers_not_a_magnet():
    magnet = (
        f"magnet:?xt=urn:btih:{HASH}&dn=Movie"
        "&tr=udp%3A%2F%2Ftracker.example%3A1337%2Fannounce&tr=https://t.example/announce"
    )
    sources = stremio_sources(HASH, magnet)
    assert sources[0] == f"dht:{HASH}"
    assert "tracker:udp://tracker.example:1337/announce" in sources
    assert "tracker:https://t.example/announce" in sources
    assert not any(s.startswith("magnet:") for s in sources)


def test_trackerless_magnet_still_gets_public_trackers():
    sources = stremio_sources(HASH, f"magnet:?xt=urn:btih:{HASH}")
    assert sources[0] == f"dht:{HASH}"
    assert any(s.startswith("tracker:udp://tracker.opentrackr.org") for s in sources)


def test_duplicate_and_junk_trackers_are_dropped():
    magnet = f"magnet:?xt=urn:btih:{HASH}&tr=udp://tracker.opentrackr.org:1337/announce&tr=javascript:alert(1)"
    sources = stremio_sources(HASH, magnet)
    assert sources.count("tracker:udp://tracker.opentrackr.org:1337/announce") == 1
    assert not any("javascript" in s for s in sources)


def test_no_magnet():
    assert stremio_sources(HASH, None)[0] == f"dht:{HASH}"


def test_p2p_stream_uses_stremio_sources():
    torrent = TorrentResult(
        title="Movie.2026.1080p",
        info_hash=HASH,
        magnet=f"magnet:?xt=urn:btih:{HASH}&tr=udp://t.example:80/announce",
        source="zilean",
    )
    stream = build_stream(torrent, cache_status_map={}, has_debrid=False, base_url="https://c", config="cfg")
    assert stream["infoHash"] == HASH
    assert stream["sources"][0] == f"dht:{HASH}"
    assert "tracker:udp://t.example:80/announce" in stream["sources"]
