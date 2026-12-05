"""
The /admin dashboard: usage, source health, caches and fake torrents.

Off unless ADMIN_PASSWORD is set. The browser asks for it with HTTP Basic
authentication (any user name); serve Cauldron over HTTPS so it isn't sent
in the clear. Repeated wrong passwords from one IP are refused for a while.
"""

import base64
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

_MAX_FAILURES = 10
_LOCKOUT_SECONDS = 15 * 60
_failures: dict[str, list[float]] = defaultdict(list)


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _require_admin(request: Request) -> str:
    """The admin password, once the request has proved it knows it."""

    password = get_settings().admin_password
    if not password:
        # Without a password the dashboard doesn't exist.
        raise HTTPException(status_code=404)

    ip = _client_ip(request)
    now = time.monotonic()
    recent = [t for t in _failures[ip] if now - t < _LOCKOUT_SECONDS]
    _failures[ip] = recent
    if len(recent) >= _MAX_FAILURES:
        raise HTTPException(status_code=429, detail="Too many wrong passwords; try again later")

    supplied = ""
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            supplied = base64.b64decode(header[6:]).decode("utf-8").split(":", 1)[1]
        except Exception:
            supplied = ""

    if supplied and secrets.compare_digest(supplied.encode(), password.encode()):
        _failures.pop(ip, None)
        return password

    if supplied:
        recent.append(now)
        logger.warning("Wrong admin password from %s", ip)

    raise HTTPException(
        status_code=401,
        detail="Admin password required",
        headers={"WWW-Authenticate": 'Basic realm="Cauldron admin", charset="UTF-8"'},
    )


def _form_token(password: str) -> str:
    """Proves a form was rendered by this dashboard (CSRF protection)."""

    return hmac.new(
        hashlib.sha256(password.encode()).digest(), b"cauldron-admin-form", "sha256"
    ).hexdigest()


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
    password = _require_admin(request)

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
        headers={"Cache-Control": "no-store", "X-Frame-Options": "DENY"},
    )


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
