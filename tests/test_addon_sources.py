import httpx
import pytest

from app import http_client
from app.config import Settings
from app.scrapers import comet as comet_module
from app.scrapers import mediafusion as mediafusion_module


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://comet.example", "https://comet.example"),
        ("https://comet.example/", "https://comet.example"),
        ("https://comet.example/abc123/manifest.json", "https://comet.example/abc123"),
        ("  http://comet:8001  ", "http://comet:8001"),
        ("", ""),
        (None, ""),
    ],
)
def test_addon_base_url(value, expected):
    assert Settings.addon_base_url(value) == expected


def test_defaults_keep_public_instances(monkeypatch):
    monkeypatch.delenv("COMET_URL", raising=False)
    monkeypatch.delenv("MEDIAFUSION_URL", raising=False)
    settings = Settings(_env_file=None)

    assert settings.comet_url == "https://comet.forthewizards.uk"
    assert settings.mediafusion_url == "https://mediafusion.forthewizards.uk"


@pytest.fixture
def requests_seen(monkeypatch):
    seen = []

    def handler(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={"streams": []})

    monkeypatch.setattr(http_client, "_client", httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    yield seen
    monkeypatch.setattr(http_client, "_client", None)


@pytest.mark.parametrize(
    ("module", "cls", "attr"),
    [
        (comet_module, "CometScraper", "comet_url"),
        (mediafusion_module, "MediaFusionScraper", "mediafusion_url"),
    ],
)
async def test_scraper_uses_configured_url(monkeypatch, requests_seen, module, cls, attr):
    monkeypatch.setattr(module.settings, attr, "http://addon.internal:8001/cfg/manifest.json")

    await getattr(module, cls)().search("x", imdb_id="tt1", season="2", episode="3", media_type="series")

    assert requests_seen == ["http://addon.internal:8001/cfg/stream/series/tt1:2:3.json"]


@pytest.mark.parametrize(
    ("module", "cls", "attr"),
    [
        (comet_module, "CometScraper", "comet_url"),
        (mediafusion_module, "MediaFusionScraper", "mediafusion_url"),
    ],
)
async def test_empty_url_disables_source(monkeypatch, requests_seen, module, cls, attr):
    monkeypatch.setattr(module.settings, attr, "")

    assert await getattr(module, cls)().search("x", imdb_id="tt1", media_type="movie") == []
    assert requests_seen == []
