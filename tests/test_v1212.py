"""v1.2.12: hide trailers, and WEB-DLs of a film still in cinemas."""

from datetime import date

import httpx
import pytest
from fastapi.testclient import TestClient

from app import http_client
from app.api import stremio
from app.api.metadata import resolve_media
from app.filtering.prerelease import drop_impossible, in_cinema_window, is_trailer, source_kind
from app.main import app
from app.models import TorrentResult

CONFIG_ID = "0123456789abcdef0123456789abcdef"
RELEASED = "2026-12-18T00:00:00.000Z"
TODAY = date(2027, 1, 1)

# What Cauldron returned for Dune: Part Three two weeks after it opened.
DUNE = [
    "Dune.Part.Three.2026.1080p.CAM.EN-OnlyFlix",
    "Dune.Part.Three.2026.CAM.EN-OnlyFlix",
    "DUNE: PART THREE (2026) 1080p WEB-DL [PT-BR Dub]",
    "Dune: Part Three (2026) TSRip [H.264] [AD]",
    "Dune: Part Three (2026) Rus 1080р TELESYNC ViruseProject",
    "Дюна: Часть Третья / Dune: Part Three [2026, фантастика, боевик, драма, ProRes encode, "
    "DTS-HD MA/AC-3 5.1 ENG] Трейлер #1 (IMAX4K)",
    "Dune.Part.Three.2026.TS.1080p.RU.UA",
    "Dune Part Three 2026 [Bolly4u org] HDTC Hindi 480p 400MB",
    "Dune.Part.Three.2026.1080p.CAMRip.LAT.ENG.DUB.1XBET.mp4",
    "Dune Part Three 2026 1080p HD h264- ETHEL",
    "dune-part-three-2026-trailer-1-4k-uhd-lossless",
    "Dune Part Three 2026 1080p WEB h264-FLUX",
    "Dune Part Three (2026) (1080P)",
    "Dune Part Three 2026 1080p WEB h264-KOGi",
    "Dune Part Three 2026 Pm TELECINE 1080p",
    "Dune.Part.Three.PROPER.TVHUB.FILM.CAMRip.720p.mkv",
]
DUNE_FAKES = {
    "DUNE: PART THREE (2026) 1080p WEB-DL [PT-BR Dub]",
    DUNE[5],
    "dune-part-three-2026-trailer-1-4k-uhd-lossless",
    "Dune Part Three 2026 1080p WEB h264-FLUX",
    "Dune Part Three 2026 1080p WEB h264-KOGi",
}


def _results(names):
    return [
        TorrentResult(title=name, info_hash=f"{i:040x}", magnet="magnet:?", source="knaben")
        for i, name in enumerate(names)
    ]


def _movie(title="Dune: Part Three", released=RELEASED):
    return {"type": "movie", "title": title, "released": released}


def test_dune_fakes_and_trailers_are_hidden_and_cams_kept():
    kept, trailers, premature = drop_impossible(_results(DUNE), _movie(), TODAY)

    assert {r.title for r in kept} == set(DUNE) - DUNE_FAKES
    assert (trailers, premature) == (2, 3)


def test_streaming_release_without_cams_keeps_web_dl():
    names = ["Some Film 2026 1080p WEB-DL DDP5.1 H.264-FLUX", "Some Film 2026 2160p WEBRip"]

    kept, _, premature = drop_impossible(_results(names), _movie("Some Film"), TODAY)

    assert [r.title for r in kept] == names
    assert premature == 0


def test_web_dl_kept_once_cinema_window_is_over():
    names = ["Dune Part Three 2026 CAM", "Dune Part Three 2026 1080p WEB-DL"]

    kept, _, _ = drop_impossible(_results(names), _movie(), date(2027, 1, 17))

    assert [r.title for r in kept] == names


def test_no_release_date_means_no_cinema_filter():
    names = ["Dune Part Three 2026 CAM", "Dune Part Three 2026 1080p WEB-DL"]

    kept, _, _ = drop_impossible(_results(names), _movie(released=None), TODAY)

    assert [r.title for r in kept] == names


def test_series_only_lose_trailers():
    names = ["Show S01E01 1080p WEB", "Show S01E01 CAM", "Show Season 2 Official Trailer 1080p"]
    media = {"type": "series", "title": "Show", "released": RELEASED}

    kept, trailers, premature = drop_impossible(_results(names), media, TODAY)

    assert [r.title for r in kept] == names[:2]
    assert (trailers, premature) == (1, 0)


@pytest.mark.parametrize(
    "name, title, expected",
    [
        ("Trailer Park Boys S01E01 720p", "Trailer Park Boys", False),
        ("Film 2026 Teaser 4K", "Film", True),
        ("Film 2026 Bande-Annonce VF", "Film", True),
        ("Film 2026 Tráiler Oficial", "Film", True),
        ("Film 2026 1080p BluRay", "Film", False),
    ],
)
def test_is_trailer(name, title, expected):
    assert is_trailer(name, title) is expected


@pytest.mark.parametrize(
    "name, title, expected",
    [
        ("Charlotte's Web 2006 1080p BluRay", "Charlotte's Web", "home"),
        ("Charlotte's Web 2006 DVDScr", "Charlotte's Web", "cinema"),
        ("Charlotte's Web 2006 1080p", "Charlotte's Web", None),
        ("Film 2026 Blu-Ray 1080p", "Film", "home"),
        ("Film.2026.HDTS.WEB.x264", "Film", "cinema"),
        ("Film 2026 1080p", "Film", None),
    ],
)
def test_source_kind(name, title, expected):
    assert source_kind(name, title) == expected


def test_cinema_window():
    assert in_cinema_window(RELEASED, date(2026, 12, 10))  # not out yet
    assert in_cinema_window(RELEASED, date(2027, 1, 16))
    assert not in_cinema_window(RELEASED, date(2027, 1, 17))
    assert not in_cinema_window("not a date", TODAY)
    assert not in_cinema_window(None, TODAY)


@pytest.fixture
def cinemeta(monkeypatch):
    def handler(request):
        return httpx.Response(
            200, json={"meta": {"name": "Some Premiere", "year": "2026", "released": RELEASED}}
        )

    monkeypatch.setattr(
        http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler))
    )
    yield
    monkeypatch.setattr(http_client, "_client", None)


async def test_resolve_media_passes_cinemeta_release_date(cinemeta):
    media = await resolve_media("movie", "tt99912120")

    assert media["released"] == RELEASED


def test_stream_route_hides_dune_fakes(monkeypatch):
    async def fake_resolve_media(type_, id_):
        return {
            "type": "movie",
            "imdb_id": "tt31378509",
            "title": "Dune: Part Three",
            "year": 2026,
            "aliases": [],
            "season": None,
            "episode": None,
            # Recent enough that the cinema window is open whenever this runs.
            "released": date.today().isoformat(),
        }

    async def fake_search_all(*args, **kwargs):
        return _results(DUNE)

    monkeypatch.setattr(stremio, "load_config", lambda config_id: {})
    monkeypatch.setattr(stremio, "resolve_media", fake_resolve_media)
    monkeypatch.setattr(stremio, "search_all", fake_search_all)

    response = TestClient(app).get(f"/{CONFIG_ID}/stream/movie/tt31378509.json")

    assert response.status_code == 200
    shown = {s["infoHash"] for s in response.json()["streams"]}
    fake_hashes = {f"{i:040x}" for i, name in enumerate(DUNE) if name in DUNE_FAKES}
    assert shown
    assert not shown & fake_hashes
