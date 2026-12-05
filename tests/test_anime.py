"""Kitsu IDs: anime requests from Stremio anime catalogs."""

from contextlib import asynccontextmanager

import pytest
from fastapi.testclient import TestClient

from app import anime
from app.api import stremio
from app.main import app
from app.models import TorrentResult
from app.scrapers.public_scraper import PublicScraper
from app.scrapers.title_matching import result_matches_request
from app.season_packs import pick_episode_file
from tests.test_season_packs import CONFIG_ID


@pytest.mark.parametrize(
    ("id_", "parsed"),
    [
        ("kitsu:7442:5", ("7442", 5)),
        ("kitsu:7442", ("7442", None)),
        ("kitsu:abc:1", None),
        ("tt123:1:2", None),
    ],
)
def test_parse_kitsu_id(id_, parsed):
    assert anime.parse_kitsu_id(id_) == parsed


@pytest.mark.parametrize(
    ("title", "split"),
    [
        ("Shingeki no Kyojin Season 2", ("Shingeki no Kyojin", 2)),
        ("Sousou no Frieren 2nd Season", ("Sousou no Frieren", 2)),
        ("Oshi no Ko S3", ("Oshi no Ko", 3)),
        ("Sousou no Frieren", ("Sousou no Frieren", None)),
        ("Mob Psycho 100", ("Mob Psycho 100", None)),
    ],
)
def test_split_title_season(title, split):
    assert anime.split_title_season(title) == split


@pytest.mark.parametrize(
    ("release", "season", "episode", "matches"),
    [
        ("[SubsPlease] Sousou no Frieren - 05 (1080p) [ABCD1234].mkv", 1, 5, True),
        ("[SubsPlease] Sousou no Frieren - 15 (1080p)", 1, 5, False),
        ("[Erai-raws] Shingeki no Kyojin Season 2 - 05 [1080p]", 2, 5, True),
        ("[Erai-raws] Shingeki no Kyojin S2 - 05 [1080p]", 2, 5, True),
        ("Shingeki no Kyojin S02E05 1080p WEB", 2, 5, True),
        ("[Group] Shingeki no Kyojin - 05 [1080p]", 2, 5, False),
        ("[Group] Shingeki no Kyojin Season 3 - 05 [1080p]", 2, 5, False),
        ("Frieren Beyond Journeys End S01E05 1080p", 1, 5, True),
    ],
)
def test_anime_episode_matching(release, season, episode, matches):
    assert anime.episode_matches(release, season, episode) is matches


def _r(title):
    return TorrentResult(title=title, info_hash="a" * 40, magnet="magnet:?", source="nyaa")


@pytest.mark.parametrize(
    ("release", "matches"),
    [
        ("[SubsPlease] Sousou no Frieren - 05 (1080p) [ABCD1234].mkv", True),
        ("[ASW] Frieren - 05 [1080p HEVC]", True),
        ("Frieren Beyond Journeys End S01E05 1080p WEB", True),
        ("[SubsPlease] Sousou no Frieren Fanart Collection - 05", False),
        ("[SubsPlease] Boku no Hero Academia - 05 (1080p)", False),
    ],
)
def test_anime_title_filter(release, matches):
    assert result_matches_request(
        _r(release),
        "Sousou no Frieren",
        anime.ANIME,
        "1",
        "5",
        aliases=["Frieren", "Frieren: Beyond Journey's End"],
    ) is matches


def test_anime_queries_put_the_episode_first():
    assert PublicScraper()._build_queries("Sousou no Frieren", "1", "5", anime.ANIME) == [
        "Sousou no Frieren 05",
        "Sousou no Frieren",
    ]


def test_pack_playback_finds_anime_style_episode_files():
    files = [
        ("[SubsPlease] Sousou no Frieren - 04 (1080p).mkv", 10),
        ("[SubsPlease] Sousou no Frieren - 05 (1080p).mkv", 10),
        ("[SubsPlease] Sousou no Frieren - 15 (1080p).mkv", 10),
    ]
    assert pick_episode_file(files, 1, 5) == 1


KITSU_ANSWER = {
    "data": {
        "id": "46474",
        "type": "anime",
        "attributes": {
            "canonicalTitle": "Sousou no Frieren",
            "titles": {"en": "Frieren: Beyond Journey's End", "en_jp": "Sousou no Frieren"},
            "abbreviatedTitles": ["Frieren"],
            "startDate": "2023-09-29",
            "episodeCount": 28,
            "subtype": "TV",
        },
    }
}


class _Response:
    def __init__(self, payload, status=200):
        self.payload, self.status_code = payload, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def _fake_kitsu(monkeypatch, payload, status=200):
    seen = []

    class Client:
        async def get(self, url, headers=None):
            seen.append(url)
            return _Response(payload, status)

    @asynccontextmanager
    async def session(**kwargs):
        yield Client()

    monkeypatch.setattr(anime, "http_session", session)
    return seen


async def test_resolve_kitsu(monkeypatch):
    seen = _fake_kitsu(monkeypatch, KITSU_ANSWER)

    media = await anime.resolve_kitsu("kitsu:46474:5")

    assert seen == ["https://kitsu.app/api/edge/anime/46474"]
    assert media["type"] == anime.ANIME
    assert media["imdb_id"] == "kitsu:46474"
    assert media["title"] == "Sousou no Frieren"
    assert "Frieren" in media["aliases"]
    assert (media["season"], media["episode"], media["year"]) == (1, 5, 2023)
    assert media["exists"]


async def test_resolve_kitsu_episode_far_past_the_end(monkeypatch):
    _fake_kitsu(monkeypatch, KITSU_ANSWER)
    assert not (await anime.resolve_kitsu("kitsu:46474:300"))["exists"]


def test_stream_endpoint_serves_kitsu_ids(monkeypatch):
    _fake_kitsu(monkeypatch, KITSU_ANSWER)
    seen = {}

    async def search_all(query, **kwargs):
        seen.update(kwargs, query=query)
        return [
            TorrentResult(
                title="[SubsPlease] Sousou no Frieren - 05 (1080p)",
                info_hash="b" * 40,
                magnet="magnet:?",
                source="nyaa",
            ),
            TorrentResult(
                title="[SubsPlease] Sousou no Frieren - 06 (1080p)",
                info_hash="c" * 40,
                magnet="magnet:?",
                source="nyaa",
            ),
        ]

    monkeypatch.setattr(stremio, "load_config", lambda _: {"provider": "p2p"})
    monkeypatch.setattr(stremio, "search_all", search_all)

    streams = TestClient(app).get(f"/{CONFIG_ID}/stream/anime/kitsu:46474:5.json").json()["streams"]

    assert seen["query"] == "Sousou no Frieren"
    assert seen["media_type"] == anime.ANIME
    assert seen["imdb_id"] == "kitsu:46474"
    assert [s["infoHash"] for s in streams] == ["b" * 40]


def test_manifest_declares_kitsu():
    manifest = TestClient(app).get(f"/{CONFIG_ID}/manifest.json").json()
    assert "kitsu" in manifest["idPrefixes"]
    assert "anime" in manifest["types"]
