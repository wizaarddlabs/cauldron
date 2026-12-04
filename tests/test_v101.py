"""v1.0.1: language as a sort criterion, driven by preferred languages."""

import pytest
from fastapi.testclient import TestClient

from app.api import stremio
from app.filtering.sorting import sort_torrents, with_language_criterion
from app.main import app
from app.models import TorrentResult
from tests.test_season_packs import CONFIG_ID


def _r(title, h, seeders=1):
    return TorrentResult(
        title=title, info_hash=h * 40, magnet="magnet:?", source="x", seeders=seeders
    )


FRENCH = _r("Movie.2024.FRENCH.1080p.WEB", "a", seeders=5)
ENGLISH = _r("Movie.2024.1080p.WEB", "b", seeders=50)


def _hashes(results):
    return [r.info_hash[0] for r in results]


def test_language_criterion_ranks_preferred_languages_first():
    results = sort_torrents(
        [ENGLISH, FRENCH], ["language", "seeders"], preferred_languages=["french"]
    )
    assert _hashes(results) == ["a", "b"]


def test_language_criterion_without_preferred_languages_ties():
    results = sort_torrents([FRENCH, ENGLISH], ["language", "seeders"])
    assert _hashes(results) == ["b", "a"]


def test_language_criterion_respects_its_priority():
    results = sort_torrents(
        [FRENCH, ENGLISH], ["seeders", "language"], preferred_languages=["french"]
    )
    assert _hashes(results) == ["b", "a"]


@pytest.mark.parametrize(
    ("criteria", "preferred", "expected"),
    [
        (["cached", "resolution"], ["french"], ["cached", "language", "resolution"]),
        (["resolution", "seeders"], ["french"], ["language", "resolution", "seeders"]),
        (["seeders", "language"], ["french"], ["seeders", "language"]),
        (["cached", "resolution"], [], ["cached", "resolution"]),
        (["Cache Status", "seeders"], ["french"], ["cached", "language", "seeders"]),
    ],
)
def test_older_configs_with_preferred_languages_gain_language(criteria, preferred, expected):
    assert with_language_criterion(criteria, preferred) == expected


def test_stream_endpoint_puts_preferred_language_first(monkeypatch):
    async def search_all(*args, **kwargs):
        return [ENGLISH, FRENCH]

    async def resolve(type_, id_):
        return {
            "type": "movie", "imdb_id": "tt1", "title": "Movie", "year": 2024,
            "aliases": [], "season": None, "episode": None,
        }

    monkeypatch.setattr(
        stremio,
        "load_config",
        lambda _: {
            "provider": "p2p",
            "sort_criteria": ["seeders", "resolution"],
            "preferred_languages": ["french"],
        },
    )
    monkeypatch.setattr(stremio, "resolve_media", resolve)
    monkeypatch.setattr(stremio, "search_all", search_all)

    streams = TestClient(app).get(f"/{CONFIG_ID}/stream/movie/tt1.json").json()["streams"]

    assert streams[0]["infoHash"] == FRENCH.info_hash


def test_settings_page_offers_language_sorting():
    html = TestClient(app).get("/").text
    assert 'data-value="language"' in html
