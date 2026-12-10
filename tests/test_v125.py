"""v1.2.5: Russian-tracker release names, rejected Real-Debrid keys."""

import httpx
import pytest

from app import http_client
from app.debrid.realdebrid import RealDebridClient
from app.filtering.episodes import title_matches_episode
from app.models import CacheStatus, TorrentResult
from app.scrapers.title_matching import result_matches_request
from app.season_packs import is_season_pack, pack_covers_season

SHOW = "A Female Student Arrives at the Imperial College"
FULL = (
    "В Имперский колледж поступает ученица / A Female Student Arrives at the Imperial College"
    " / Guo Zi Jian Lai Le Ge Nv Di Zi / Сезон: 1 / Серии: 1-30 из 30 [2021 WEB-DL 1080p]"
    " DVO (SOFTBOX) + Original"
)
PART = (
    "В Имперский колледж поступает ученица / A Female Student Arrives at the Imperial College"
    " / Сезон: 1 / Серии: 1-10 из 30 [2021 WEB-DL 1080p]"
)
SINGLE = (
    "В Имперский колледж поступает ученица / A Female Student Arrives at the Imperial College"
    " / Сезон: 1 / Серии: 5 из 30 [2021 WEB-DL 1080p]"
)
DUNE = (
    "Дюна: Часть вторая / Dune: Part Two (Дени Вильнёв / Denis Villeneuve)"
    " [2024, США, фантастика, WEB-DL 1080p]"
)


def _match(title, query=SHOW, media_type="series", season="1", episode="2", year=None):
    result = TorrentResult(title=title, info_hash="a" * 40, magnet="m", source="comet")
    return result_matches_request(result, query, media_type, season, episode, aliases=[], year=year)


def test_english_title_in_the_middle_of_a_russian_name_matches():
    assert _match(FULL)
    assert not _match("Other Show / Something Else / Сезон: 1 / Серии: 1-30 из 30")


def test_russian_season_pack_covers_only_the_listed_episodes():
    assert is_season_pack(FULL) and pack_covers_season(FULL, 1, 30)
    assert not pack_covers_season(FULL, 2, 1)
    assert _match(PART, episode="10")
    assert not _match(PART, episode="11")


def test_russian_single_episode_is_an_episode_not_a_pack():
    assert not is_season_pack(SINGLE)
    assert title_matches_episode(SINGLE, 1, 5)
    assert not title_matches_episode(SINGLE, 1, 6)
    assert _match(SINGLE, episode="5")
    assert not _match(SINGLE, episode="6")


def test_season_word_with_colon_and_ranges():
    assert pack_covers_season("Шоу / Show / Сезоны: 1-3 [2020, WEB-DL]", 2)
    assert pack_covers_season("Show Season 2 1080p", 2)  # unchanged


@pytest.mark.parametrize(
    "query, year, expected",
    [("Dune: Part Two", 2024, True), ("Dune", 2021, False), ("Dune: Part Two", 2018, False)],
)
def test_russian_movie_names(query, year, expected):
    assert _match(DUNE, query=query, media_type="movie", season=None, episode=None, year=year) is expected


@pytest.mark.parametrize("status, rejected", [(401, True), (403, True), (503, False)])
async def test_real_debrid_marks_a_rejected_key(monkeypatch, status, rejected):
    monkeypatch.setattr(
        http_client, "_client",
        httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(status, json={}))),
    )
    try:
        client = RealDebridClient("expired")
        statuses = await client.check_cache(["a" * 40])
    finally:
        monkeypatch.setattr(http_client, "_client", None)
    assert client.key_rejected is rejected
    assert statuses == {"a" * 40: CacheStatus.UNKNOWN}
