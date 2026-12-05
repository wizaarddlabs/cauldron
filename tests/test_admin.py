"""The /admin dashboard."""

import re

import pytest
from fastapi.testclient import TestClient

from app import admin, blocklist, stats
from app.config import get_settings
from app.main import app

PASSWORD = "correct horse battery staple"


def _login(client, password=PASSWORD):
    return client.post("/admin/login", data={"password": password}, follow_redirects=False)


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_password", PASSWORD)
    return TestClient(app)


@pytest.fixture
def signed_in(client):
    assert _login(client).status_code == 303
    return client


def test_dashboard_is_off_without_a_password(monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_password", None)
    client = TestClient(app)
    assert client.get("/admin").status_code == 404
    assert _login(client, "anything").status_code == 404


def test_dashboard_shows_the_sign_in_form(client):
    response = client.get("/admin")
    assert response.status_code == 200
    assert "www-authenticate" not in response.headers
    assert 'action="/admin/login"' in response.text
    assert "Users" not in response.text


def test_wrong_password_is_refused(client):
    response = _login(client, "wrong")
    assert response.status_code == 401
    assert "Wrong password" in response.text
    assert admin.COOKIE not in client.cookies
    assert 'action="/admin/login"' in client.get("/admin").text


def test_right_password_sets_a_session_cookie(client):
    response = _login(client)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin"
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/admin" in cookie
    assert PASSWORD not in cookie
    assert "Users" in client.get("/admin").text


def test_cookie_is_secure_behind_https(client):
    response = client.post(
        "/admin/login",
        data={"password": PASSWORD},
        headers={"X-Forwarded-Proto": "https"},
        follow_redirects=False,
    )
    assert "Secure" in response.headers["set-cookie"]


def test_forged_or_expired_sessions_are_refused(client, monkeypatch):
    client.cookies.set(admin.COOKIE, "9999999999." + "0" * 64, path="/admin")
    assert "Users" not in client.get("/admin").text

    _login(client)
    monkeypatch.setattr(admin.time, "time", lambda: 10**12)
    assert "Users" not in client.get("/admin").text


def test_changing_the_password_signs_everyone_out(signed_in, monkeypatch):
    monkeypatch.setattr(get_settings(), "admin_password", "a new password")
    assert "Users" not in signed_in.get("/admin").text


def test_sign_out(signed_in):
    token = re.search(r'name="token" value="([0-9a-f]+)"', signed_in.get("/admin").text).group(1)
    response = signed_in.post("/admin/logout", data={"token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert "Users" not in signed_in.get("/admin").text


def test_repeated_wrong_passwords_lock_the_ip_out(client):
    for _ in range(10):
        _login(client, "wrong")
    response = _login(client)
    assert response.status_code == 429
    assert admin.COOKIE not in client.cookies


def test_unblock_needs_a_session(client):
    blocklist.add("a" * 40, "no video")
    response = client.post("/admin/fakes/unblock", data={"info_hash": "a" * 40, "token": "x"})
    assert response.status_code == 401
    assert blocklist.is_blocked("a" * 40)


def test_dashboard_shows_usage(signed_in):
    client = signed_in
    stats.record_stream("0123456789abcdef0123456789abcdef", "anime", ["torbox"])
    stats.record_playback("torbox", "resolved")
    stats.record_source("nyaa", 0.4, 12)
    blocklist.add("a" * 40, "no video file among this torrent's 1 files (x.exe)")

    response = client.get("/admin")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    html = response.text
    for text in ("torbox", "anime", "nyaa", "a" * 40, "x.exe"):
        assert text in html
    assert stats.config_counts()["active_day"] == 1


def test_unblock_needs_the_form_token(signed_in):
    client = signed_in
    blocklist.add("a" * 40, "no video")
    html = client.get("/admin").text
    token = re.search(r'name="token" value="([0-9a-f]+)"', html).group(1)

    forged = client.post(
        "/admin/fakes/unblock", data={"info_hash": "a" * 40, "token": "0" * 64}
    )
    assert forged.status_code == 403
    assert blocklist.is_blocked("a" * 40)

    done = client.post(
        "/admin/fakes/unblock",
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
