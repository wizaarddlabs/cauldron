"""v1.1.7: P2P streams play the file the scraper named (Comet/MediaFusion fileIdx)."""

import pytest

from app.api.stream_format import build_stream
from app.scrapers.aggregator import _filter_and_merge
from app.scrapers.base import stream_file_idx
from tests.test_v116 import COMET_RESULT


def _p2p(torrent, **kw):
    return build_stream(torrent, cache_status_map={}, has_debrid=False, base_url="https://c", config="cfg", **kw)


def test_p2p_stream_plays_the_scrapers_file():
    torrent = COMET_RESULT.model_copy(update={"file_idx": 21})
    assert _p2p(torrent)["fileIdx"] == 21


def test_p2p_stream_without_file_idx_has_none():
    assert "fileIdx" not in _p2p(COMET_RESULT)


def test_p2p_pack_needs_a_file_idx():
    pack = COMET_RESULT.model_copy(update={"title": "Fringe.S01-S05.COMPLETE.SERIES.1080p"})
    assert _p2p(pack, episode=(2, 20)) is None
    stream = _p2p(pack.model_copy(update={"file_idx": 21}), episode=(2, 20))
    assert stream["fileIdx"] == 21


@pytest.mark.parametrize(
    ("value", "expected"),
    [(3, 3), ("7", 7), (None, None), (-1, None), ("x", None), (True, None)],
)
def test_stream_file_idx(value, expected):
    assert stream_file_idx({"fileIdx": value}) == expected


def test_dedupe_keeps_file_idx_when_other_copy_wins():
    comet = COMET_RESULT.model_copy(update={"file_idx": 21, "seeders": 5})
    other = COMET_RESULT.model_copy(update={"title": "Fringe.S01-S05.COMPLETE.1080p", "source": "tpb", "seeders": 50})
    [kept] = _filter_and_merge([[comet], [other]], "Fringe", "series", "2", "20", log=False)
    assert kept.source == "tpb" and kept.file_idx == 21
