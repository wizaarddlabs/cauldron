"""
Real-Debrid API client.
Docs: https://api.real-debrid.com/
"""


import logging

import httpx

from app.config import get_settings
from app.debrid.base import DebridClient, file_entry
from app.http_client import http_session
from app.models import CacheStatus, ResolveResponse

settings = get_settings()
logger = logging.getLogger(__name__)

# Most recent account torrents to look through.
_LIBRARY_LIMIT = 1000

# Account torrents worth reusing at playback rather than adding again.
_REUSABLE_STATUSES = {"downloaded", "downloading", "queued", "compressing", "uploading"}


class RealDebridClient(DebridClient):

    provider_name = "realdebrid"

    def __init__(self, api_key: str):
        super().__init__(api_key)

        self._base = settings.realdebrid_api_base

        self._headers = {
            "Authorization": f"Bearer {api_key}"
        }


    async def library(self) -> list[dict]:
        """
        The account's torrents (most recent first): what the user has added,
        with each one's hash and status.
        """

        async with http_session(timeout=15) as client:
            resp = await client.get(
                f"{self._base}/torrents",
                headers=self._headers,
                params={"limit": _LIBRARY_LIMIT},
            )

            # 204: no torrents in the account.
            if resp.status_code == 204:
                return []

            resp.raise_for_status()
            data = resp.json()

        return [t for t in data if isinstance(t, dict)] if isinstance(data, list) else []

    async def check_cache(
        self,
        info_hashes: list[str]
    ) -> dict[str, CacheStatus]:
        """
        Real-Debrid has disabled its instant-availability endpoint, so there
        is no way to ask whether a torrent is cached. Torrents already
        downloaded in the user's own account are certain to play instantly;
        everything else is unknown (not "uncached").
        """

        if not info_hashes:
            return {}

        try:
            ready = {
                str(t.get("hash") or "").lower()
                for t in await self.library()
                if t.get("status") == "downloaded"
            }
        except Exception as exc:
            if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in (401, 403):
                # Invalid or expired token (403: account locked or no premium).
                self.key_rejected = True
            logger.warning("Real-Debrid library lookup failed: %s", type(exc).__name__)
            ready = set()

        return {
            h: CacheStatus.CACHED if h.lower() in ready else CacheStatus.UNKNOWN
            for h in info_hashes
        }

    async def find_existing(self, info_hash: str) -> str | None:
        """ID of a usable torrent with this hash already in the account."""

        info_hash = info_hash.lower()

        for torrent in await self.library():
            if (
                str(torrent.get("hash") or "").lower() == info_hash
                and torrent.get("status") in _REUSABLE_STATUSES
                and torrent.get("id")
            ):
                return str(torrent["id"])

        return None


    async def add_magnet(
        self,
        magnet: str
    ) -> str:

        url = f"{self._base}/torrents/addMagnet"

        async with http_session(timeout=15) as client:

            resp = await client.post(
                url,
                headers=self._headers,
                data={
                    "magnet": magnet
                }
            )

            resp.raise_for_status()

            torrent_id = resp.json()["id"]


            select_url = (
                f"{self._base}"
                f"/torrents/selectFiles/"
                f"{torrent_id}"
            )


            await client.post(
                select_url,
                headers=self._headers,
                data={
                    "files": "all"
                }
            )


        return torrent_id



    async def list_files(
        self,
        torrent_id: str
    ) -> list[dict]:

        url = (
            f"{self._base}"
            f"/torrents/info/"
            f"{torrent_id}"
        )

        async with http_session(timeout=15) as client:

            resp = await client.get(
                url,
                headers=self._headers
            )

            resp.raise_for_status()

            return resp.json().get(
                "files",
                []
            )


    async def download_status(self, torrent_id: str) -> str | None:
        async with http_session(timeout=15) as client:
            resp = await client.get(
                f"{self._base}/torrents/info/{torrent_id}", headers=self._headers
            )
            resp.raise_for_status()
            info = resp.json()

        status = str(info.get("status") or "")
        if status in ("", "downloaded", "waiting_files_selection"):
            return None
        progress = info.get("progress")
        return f"{status} ({progress:.0f}%)" if isinstance(progress, int | float) else status

    async def playable_files(self, torrent_id: str) -> list[tuple[str, int | None]]:
        # links[] (what file_index counts) holds one entry per selected file.
        files = [f for f in await self.list_files(torrent_id) if isinstance(f, dict)]
        if any("selected" in f for f in files):
            files = [f for f in files if f.get("selected")]
        return [file_entry(f) for f in files]

    async def get_playback_link(
        self,
        torrent_id: str,
        file_index: int | None = None
    ) -> ResolveResponse:

        async with http_session(timeout=15) as client:

            info_resp = await client.get(
                f"{self._base}/torrents/info/{torrent_id}",
                headers=self._headers
            )

            info_resp.raise_for_status()

            info = info_resp.json()

            # Check if torrent is ready to download
            status = info.get("status", "")
            if status not in ["downloaded", "waiting_files_selection"]:
                # Torrent not ready yet, return error to indicate it needs time
                raise RuntimeError(
                    f"Torrent not ready on Real-Debrid (status: {status})"
                )

            links = info.get(
                "links",
                []
            )


            if not links:
                raise RuntimeError(
                    "Torrent not ready on Real-Debrid - no links available"
                )


            idx = (
                file_index
                if file_index is not None
                and file_index < len(links)
                else 0
            )


            restricted_link = links[idx]


            unrestrict_resp = await client.post(
                f"{self._base}/unrestrict/link",
                headers=self._headers,
                data={
                    "link": restricted_link
                }
            )


            unrestrict_resp.raise_for_status()

            unrestricted = unrestrict_resp.json()


        return ResolveResponse(
            playback_url=unrestricted["download"],
            file_name=unrestricted.get("filename"),
            provider="realdebrid"
        )
