"""v1.2.0: Knaben, UIndex, IlCorsaroNero and the Italian-user search."""

import asyncio

import pytest

from app.api.stremio import wants_italian
from app.cache import store
from app.models import TorrentResult
from app.scrapers import aggregator
from app.scrapers.public.common import parse_size
from app.scrapers.public.ilcorsaronero import (
    _priority,
    magnet_from_detail,
    parse_corsaro_search,
)
from app.scrapers.public.knaben import parse_knaben_hits
from app.scrapers.public.uindex import parse_uindex_html
from app.scrapers.public_scraper import PublicScraper

H1 = "a" * 40
H2 = "b" * 40


def test_sizes_with_comma_decimals_and_binary_units():
    assert parse_size("1,4 GB") == parse_size("1.4 GB")
    assert parse_size("2.1 GiB") == int(2.1 * 1024**3)
    assert parse_size("1,234.5 MB") == int(1234.5 * 1024**2)
    assert parse_size("700 MB") == 700 * 1024**2


def test_knaben_hits_are_parsed_and_non_video_anime_skipped():
    hits = [
        {
            "title": "Dune Part Two 2024 1080p WEB-DL",
            "hash": H1.upper(),
            "magnetUrl": f"magnet:?xt=urn:btih:{H1}",
            "bytes": 4_000_000_000,
            "seeders": 120,
            "peers": 7,
            "tracker": "1337x",
            "categoryId": [3000000],
        },
        {"title": "OST", "hash": H2, "categoryId": [6005000]},
        {"title": "No hash at all", "categoryId": [3000000]},
    ]
    results = parse_knaben_hits(hits)
    assert len(results) == 1
    r = results[0]
    assert r.info_hash == H1
    assert r.source == "knaben"
    assert r.indexer == "knaben/1337x"
    assert r.seeders == 120 and r.size_bytes == 4_000_000_000
    assert r.quality == "1080P"


UINDEX_HTML = f"""
<table><tbody>
<tr><th>Cat</th><th>Name</th><th>Size</th><th>Age</th><th>S</th><th>L</th></tr>
<tr>
  <td><a href="/search.php?c=1">Movies</a></td>
  <td><a href="magnet:?xt=urn:btih:{H1}&amp;dn=x">M</a>
      <a href="/details.php?id=1">Dune Part Two 2024 2160p</a></td>
  <td>12,5 GB</td><td>1 day</td><td>1,204</td><td>33</td>
</tr>
</tbody></table>
"""


def test_uindex_rows_are_parsed():
    results = parse_uindex_html(UINDEX_HTML)
    assert len(results) == 1
    r = results[0]
    assert r.title == "Dune Part Two 2024 2160p"
    assert r.info_hash == H1
    assert r.seeders == 1204 and r.leechers == 33
    assert r.size_bytes == parse_size("12.5 GB")
    assert r.source == "uindex"


CORSARO_HTML = """
<table><tbody>
<tr><td><span>Film</span></td><th><a href="/torrent/1/dune">Dune Parte Due 2024 iTA</a></th>
    <td>x</td><td>y</td><td>3,2 GB</td><td class="text-green-500">40</td><td class="text-red-500">2</td></tr>
<tr><td><span>Musica</span></td><th><a href="/torrent/2/ost">Dune OST</a></th>
    <td>x</td><td>y</td><td>100 MB</td><td class="text-green-500">5</td><td class="text-red-500">0</td></tr>
<tr><td><span>Serie TV</span></td><th><a href="/torrent/3/s">Dune Prophecy S01</a></th>
    <td>x</td><td>y</td><td>10 GB</td><td class="text-green-500">9</td><td class="text-red-500">1</td></tr>
</tbody></table>
"""


def test_corsaro_search_keeps_only_the_requested_categories():
    movies = parse_corsaro_search(CORSARO_HTML, "movie")
    assert [row["path"] for row in movies] == ["/torrent/1/dune"]
    assert movies[0]["seeders"] == 40
    assert movies[0]["size_bytes"] == parse_size("3.2 GB")
    series = parse_corsaro_search(CORSARO_HTML, "series")
    assert [row["path"] for row in series] == ["/torrent/3/s"]


def test_corsaro_magnet_from_detail_page():
    html = f'<div><a class="w-full" href="magnet:?xt=urn:btih:{H1}&dn=x">Magnet</a></div>'
    assert magnet_from_detail(html).startswith(f"magnet:?xt=urn:btih:{H1}")
    assert magnet_from_detail(f"<script>var m='magnet:?xt=urn:btih:{H2}';</script>")
    assert magnet_from_detail("<p>nothing</p>") is None


def test_corsaro_priority_prefers_the_episode_then_the_season():
    assert _priority("Serie S02E05 iTA", "2", "5") == 0
    assert _priority("Serie S02 Completa iTA", "2", "5") == 1
    assert _priority("Serie Stagione 2 iTA", "2", "5") == 1
    assert _priority("Serie S03E05", "2", "5") == 2


@pytest.mark.parametrize(
    ("cfg", "expected"),
    [
        ({"language": ["Italian"]}, True),
        ({"required_languages": ["italian"]}, True),
        ({"preferred_languages": ["english", "italian"]}, True),
        ({"language": ["english"]}, False),
        ({}, False),
        (None, False),
    ],
)
def test_wants_italian(cfg, expected):
    assert wants_italian(cfg) is expected


def test_knaben_and_uindex_are_public_sources_for_everyone(monkeypatch):
    from app.scrapers import public_scraper

    monkeypatch.setattr(public_scraper.settings, "knaben_enabled", True)
    monkeypatch.setattr(public_scraper.settings, "uindex_enabled", True)
    monkeypatch.setattr(
        PublicScraper, "_start", lambda self, sources: [(n, None) for n, on, _ in sources if on]
    )
    names = [name for name, _ in PublicScraper().site_searches("Dune", media_type="movie")]
    assert "knaben" in names and "uindex" in names
    assert "ilcorsaronero" not in names


class FakePublic(PublicScraper):
    name = "public"

    def __init__(self):
        super().__init__()
        self.italian_calls = []

    def site_searches(self, query, **kwargs):
        async def tpb():
            return [TorrentResult(title="Dune Part Two 2024 1080p", info_hash=H1,
                                  magnet="magnet:?", source="tpb", seeders=5)]
        return [("tpb", tpb())]

    def italian_searches(self, titles, **kwargs):
        self.italian_calls.append((titles, kwargs))

        async def corsaro():
            return [
                TorrentResult(title="Dune Parte Due 2024 iTA 1080p", info_hash=H2,
                              magnet="magnet:?", source="ilcorsaronero", seeders=40),
                # Already found by the shared search: not added twice.
                TorrentResult(title="Dune Part Two 2024 1080p", info_hash=H1,
                              magnet="magnet:?", source="ilcorsaronero", seeders=5),
                TorrentResult(title="Something Else Entirely 2019", info_hash="c" * 40,
                              magnet="magnet:?", source="ilcorsaronero", seeders=1),
            ]
        return [("ilcorsaronero", corsaro())]


@pytest.fixture
def fake(monkeypatch):
    monkeypatch.setattr(store.settings, "redis_url", None)
    monkeypatch.setattr(store.settings, "disable_cache", False)
    monkeypatch.setattr(store, "_redis_client", None)
    store._memory_store.clear()
    public = FakePublic()
    monkeypatch.setattr(aggregator, "_SCRAPERS", [public])

    async def it_title(imdb_id, language):
        assert language == "it"
        return "Dune - Parte due"

    monkeypatch.setattr(aggregator, "localized_title", it_title)
    return public


def test_italian_search_adds_italian_titled_releases(fake):
    async def run(italian):
        return await aggregator.search_all(
            "Dune Part Two", imdb_id="tt15239678", media_type="movie",
            year=2024, fast=True, italian=italian,
        )

    plain = asyncio.run(run(False))
    assert [r.info_hash for r in plain] == [H1]
    assert fake.italian_calls == []

    store._memory_store.clear()
    results = asyncio.run(run(True))
    hashes = [r.info_hash for r in results]
    assert set(hashes) == {H1, H2}
    assert len(hashes) == 2
    titles, kwargs = fake.italian_calls[0]
    assert titles == ["Dune - Parte due", "Dune Part Two"]
    assert kwargs["extra_title"] == "Dune - Parte due"


def test_italian_results_are_cached_separately(fake):
    async def run():
        return await aggregator.search_all(
            "Dune Part Two", imdb_id="tt15239678", media_type="movie",
            year=2024, fast=True, italian=True,
        )

    asyncio.run(run())
    asyncio.run(run())
    assert len(fake.italian_calls) == 1
