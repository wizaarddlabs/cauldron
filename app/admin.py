"""
The /admin dashboard: usage, source health, caches and fake torrents.

Off unless ADMIN_PASSWORD is set. /admin shows a sign-in form until the
password is entered; then a signed session cookie (HttpOnly, SameSite=Strict)
keeps the browser signed in for 12 hours. Changing the password signs every
session out. Serve Cauldron over HTTPS so the password isn't sent in the
clear. Repeated wrong passwords from one IP are refused for a while.
"""

import hashlib
import hmac
import logging
import secrets
import time
from collections import defaultdict
from datetime import UTC, datetime

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app import __version__, blocklist, stats
from app.cache.store import get_cache_backend_status, get_cache_stats
from app.config import get_settings
from app.scrapers import source_health
from app.web.routes import templates

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin", tags=["admin"], include_in_schema=False)

COOKIE = "cauldron_admin"
SESSION_SECONDS = 12 * 3600

_MAX_FAILURES = 10
_LOCKOUT_SECONDS = 15 * 60
_failures: dict[str, list[float]] = defaultdict(list)

_NO_STORE = {"Cache-Control": "no-store", "X-Frame-Options": "DENY"}


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _password() -> str:
    password = get_settings().admin_password
    if not password:
        # Without a password the dashboard doesn't exist.
        raise HTTPException(status_code=404)
    return password


def _sign(password: str, message: str) -> str:
    key = hashlib.sha256(password.encode()).digest()
    return hmac.new(key, message.encode(), "sha256").hexdigest()


def _session_cookie(password: str) -> str:
    expires = int(time.time()) + SESSION_SECONDS
    return f"{expires}.{_sign(password, f'session:{expires}')}"


def _signed_in(request: Request, password: str) -> bool:
    expires, _, signature = request.cookies.get(COOKIE, "").partition(".")
    if not expires.isdigit() or int(expires) < time.time():
        return False
    return secrets.compare_digest(signature, _sign(password, f"session:{expires}"))


def _locked_out(ip: str) -> bool:
    now = time.monotonic()
    _failures[ip] = [t for t in _failures[ip] if now - t < _LOCKOUT_SECONDS]
    return len(_failures[ip]) >= _MAX_FAILURES


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip()
    return request.url.scheme == "https" or forwarded == "https"


def _login_page(request: Request, error: str | None = None, status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "admin_login.html",
        {"error": error},
        status_code=status_code,
        headers=_NO_STORE,
    )


def _require_admin(request: Request) -> str:
    """The admin password, once the request carries a valid session."""

    password = _password()
    if not _signed_in(request, password):
        raise HTTPException(status_code=401, detail="Sign in at /admin first")
    return password


def _form_token(password: str) -> str:
    """Proves a form was rendered by this dashboard (CSRF protection)."""

    return _sign(password, "cauldron-admin-form")


def _uptime() -> str:
    seconds = int(time.time() - stats.STARTED)
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    return f"{days}d {hours}h" if days else f"{hours}h {seconds // 60}m"


def _source_rows() -> list[dict]:
    names = sorted(set(stats.sources) | set(source_health._paused_until))
    rows = []
    for name in names:
        counts = stats.sources.get(name, {})
        searches = counts.get("searches", 0)
        ok = searches - counts.get("failures", 0)
        left = source_health.seconds_left(name)
        rows.append({
            "name": name,
            "searches": searches,
            "failures": counts.get("failures", 0),
            "average_results": round(counts.get("results", 0) / ok, 1) if ok else 0,
            "average_seconds": round(counts.get("milliseconds", 0) / searches / 1000, 2)
            if searches else 0,
            "paused_minutes": (round(left / 60) or 1) if left else 0,
        })
    return rows


@router.get("", response_class=HTMLResponse)
async def dashboard(request: Request):
    password = _password()
    if not _signed_in(request, password):
        return _login_page(request)

    hours = stats.hourly()
    peak = max([h["streams"] for h in hours] + [1])

    return templates.TemplateResponse(
        request,
        "admin.html",
        {
            "version": __version__,
            "uptime": _uptime(),
            "configs": stats.config_counts(),
            "streams_total": sum(stats.streams_by_type.values()),
            "streams_by_type": stats.streams_by_type.most_common(),
            "streams_by_provider": stats.streams_by_provider.most_common(),
            "playbacks": sorted(stats.playbacks.items()),
            "hours": hours,
            "peak": peak,
            "sources": _source_rows(),
            "cache": get_cache_stats(),
            "cache_backend": await get_cache_backend_status(),
            "fakes": blocklist.entries(),
            "token": _form_token(password),
            "now": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        },
        headers=_NO_STORE,
    )


@router.post("/login")
async def login(request: Request, password: str = Form("")):
    expected = _password()
    ip = _client_ip(request)

    if _locked_out(ip):
        return _login_page(
            request, "Too many wrong passwords. Try again in 15 minutes.", status_code=429
        )

    if not password or not secrets.compare_digest(password.encode(), expected.encode()):
        _failures[ip].append(time.monotonic())
        logger.warning("Wrong admin password from %s", ip)
        return _login_page(request, "Wrong password.", status_code=401)

    _failures.pop(ip, None)
    response = RedirectResponse("/admin", status_code=303)
    response.set_cookie(
        COOKIE,
        _session_cookie(expected),
        max_age=SESSION_SECONDS,
        path="/admin",
        httponly=True,
        samesite="strict",
        secure=_is_https(request),
    )
    return response


@router.post("/logout")
async def logout(request: Request, token: str = Form("")):
    password = _require_admin(request)
    if not secrets.compare_digest(token, _form_token(password)):
        raise HTTPException(status_code=403, detail="Invalid form token")

    response = RedirectResponse("/admin", status_code=303)
    response.delete_cookie(COOKIE, path="/admin")
    return response


@router.post("/fakes/unblock")
async def unblock(request: Request, info_hash: str = Form(...), token: str = Form(...)):
    password = _require_admin(request)

    if not secrets.compare_digest(token, _form_token(password)):
        raise HTTPException(status_code=403, detail="Invalid form token")

    if blocklist.remove(info_hash):
        logger.info("Admin unblocked torrent %s", info_hash.lower())

    return RedirectResponse("/admin#fakes", status_code=303)


def reset() -> None:
    """Forget failed logins (tests)."""
    _failures.clear()
