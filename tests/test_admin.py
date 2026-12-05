"""The /admin dashboard."""

import base64
import re

import pytest
from fastapi.testclient import TestClient

from app import admin, blocklist, stats
from app.config import get_settings
from app.main import app

PASSWORD = "correct horse battery staple"


def _auth(password=PASSWORD):
    return {"Authorization": "Basic " + base64.b64encode(f"admin:{password}".encode()).decode()}


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_password", PASSWORD)
    return TestClient(app)


def test_dashboard_is_off_without_a_password(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_password", None)
    assert TestClient(app).get("/admin", headers=_auth()).status_code == 404


def test_dashboard_asks_for_the_password(client):
    response = client.get("/admin")
    assert response.status_code == 401
    assert response.headers["www-authenticate"].startswith("Basic")
    assert client.get("/admin", headers=_auth("wrong")).status_code == 401


def test_repeated_wrong_passwords_lock_the_ip_out(client):
    for _ in range(10):
        client.get("/admin", headers=_auth("wrong"))
    assert client.get("/admin", headers=_auth()).status_code == 429


def test_dashboard_shows_usage(client):
    stats.record_stream("0123456789abcdef0123456789abcdef", "anime", ["torbox"])
    stats.record_playback("torbox", "resolved")
    stats.record_source("nyaa", 0.4, 12)
    blocklist.add("a" * 40, "no video file among this torrent's 1 files (x.exe)")

    response = client.get("/admin", headers=_auth())

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    html = response.text
    for text in ("torbox", "anime", "nyaa", "a" * 40, "x.exe"):
        assert text in html
    assert stats.config_counts()["active_day"] == 1


def test_unblock_needs_the_form_token(client):
    blocklist.add("a" * 40, "no video")
    html = client.get("/admin", headers=_auth()).text
    token = re.search(r'name="token" value="([0-9a-f]+)"', html).group(1)

    forged = client.post(
        "/admin/fakes/unblock", headers=_auth(), data={"info_hash": "a" * 40, "token": "0" * 64}
    )
    assert forged.status_code == 403
    assert blocklist.is_blocked("a" * 40)

    done = client.post(
        "/admin/fakes/unblock",
        headers=_auth(),
        data={"info_hash": "a" * 40, "token": token},
        follow_redirects=False,
    )
    assert done.status_code == 303
    assert not blocklist.is_blocked("a" * 40)


def test_inline_configs_are_only_stored_as_a_hash():
    key = stats.config_key("eyJwcm92aWRlcnMiOltdfQ")
    assert key.startswith("inline:") and "eyJ" not in key


def test_admin_reset_is_available():
    admin.reset()
