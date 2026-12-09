"""
TorBox API client.
Docs: https://api-docs.torbox.app/
"""
import asyncio
import logging

import httpx

from app.config import get_settings
from app.debrid.base import DebridClient
from app.http_client import http_session
from app.models import CacheStatus, ResolveResponse

settings = get_settings()
logger = logging.getLogger(__name__)

# Hashes per cache-check request; 255 in one URL got HTTP 414 from TorBox.
_CACHE_CHECK_BATCH = 100

# download_state values of torrents not worth reusing.
_FAILED_STATES = {"error", "failed", "stalled (no seeds)", "missingfiles"}


class TorBoxClient(DebridClient):
    provider_name = "torbox"

    def __init__(self, api_key: str):
        super().__init__(api_key)
        self._base = settings.torbox_api_base
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def check_cache(self, info_hashes: list[str]) -> dict[str, CacheStatus]:
        """
        Batches of hashes, checked concurrently: one long list makes the
        URL too long for TorBox (HTTP 414). A batch that fails marks only
        its own hashes as unknown.
        """

        if not info_hashes:
            return {}

        batches = [
            info_hashes[i:i + _CACHE_CHECK_BATCH]
            for i in range(0, len(info_hashes), _CACHE_CHECK_BATCH)
        ]
        results = await asyncio.gather(*(self._check_batch(batch) for batch in batches))

        combined: dict[str, CacheStatus] = {}
        for result in results:
            combined.update(result)
        return combined

    async def _check_batch(self, info_hashes: list[str]) -> dict[str, CacheStatus]:
        url = f"{self._base}/torrents/checkcached"
        async with http_session(timeout=15) as client:
            try:
                resp = await client.get(
                    url,
                    headers=self._headers,
                    params={"hash": ",".join(info_hashes), "format": "list"},
                )
                resp.raise_for_status()
                data = resp.json()
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (401, 403):
                    self.key_rejected = True
                logger.warning(
                    "TorBox cache check rejected (%s): %s",
                    exc.response.status_code,
                    exc.response.text[:300],
                )
                return {h: CacheStatus.UNKNOWN for h in info_hashes}
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("TorBox cache check failed: %s", exc)
                return {h: CacheStatus.UNKNOWN for h in info_hashes}

        items = data.get("data") if isinstance(data, dict) else None
        cached_hashes = {
            str(item.get("hash", "")).lower()
            for item in (items if isinstance(items, list) else [])
            if isinstance(item, dict)
        }
        return {
            h: (CacheStatus.CACHED if h.lower() in cached_hashes else CacheStatus.NOT_CACHED)
            for h in info_hashes
        }

    async def add_magnet(self, magnet: str) -> str:
        url = f"{self._base}/torrents/createtorrent"
        async with http_session(timeout=15) as client:
            resp = await client.post(
                url, headers=self._headers, data={"magnet": magnet, "seed": 1}
            )
            resp.raise_for_status()
            data = resp.json()
            return str(data["data"]["torrent_id"])

    async def find_existing(self, info_hash: str) -> str | None:
        """ID of a torrent with this hash already in the TorBox account."""

        async with http_session(timeout=15) as client:
            resp = await client.get(
                f"{self._base}/torrents/mylist",
                headers=self._headers,
                params={"bypass_cache": "true"},
            )
            resp.raise_for_status()
            items = resp.json().get("data") or []

        info_hash = info_hash.lower()

        for item in items if isinstance(items, list) else []:
            if (
                isinstance(item, dict)
                and str(item.get("hash") or "").lower() == info_hash
                and str(item.get("download_state") or "").lower() not in _FAILED_STATES
                and item.get("id") is not None
            ):
                return str(item["id"])

        return None

    async def _torrent(self, torrent_id: str) -> dict:
        url = f"{self._base}/torrents/mylist"
        async with http_session(timeout=15) as client:
            resp = await client.get(
                url, headers=self._headers, params={"id": torrent_id, "bypass_cache": "true"}
            )
            resp.raise_for_status()
            item = resp.json().get("data")
        if isinstance(item, list):
            item = item[0] if item else {}
        return item if isinstance(item, dict) else {}

    async def list_files(self, torrent_id: str) -> list[dict]:
        # "files" is null until TorBox has the torrent's metadata.
        return (await self._torrent(torrent_id)).get("files") or []

    async def download_status(self, torrent_id: str) -> str | None:
        item = await self._torrent(torrent_id)
        if not item or item.get("download_finished") or item.get("download_present"):
            return None

        state = str(item.get("download_state") or "downloading")
        progress = item.get("progress")
        if isinstance(progress, int | float):
            percent = progress * 100 if progress <= 1 else progress
            return f"{state} ({percent:.0f}%)"
        return state

    async def _file_link(self, torrent_id: str, chosen: dict) -> ResolveResponse:
        url = f"{self._base}/torrents/requestdl"
        async with http_session(timeout=15) as client:
            resp = await client.get(
                url,
                headers=self._headers,
                params={"token": self.api_key, "torrent_id": torrent_id, "file_id": chosen["id"]},
            )
            resp.raise_for_status()
            data = resp.json()

        return ResolveResponse(
            playback_url=data["data"],
            file_name=chosen.get("name") or chosen.get("short_name"),
            provider="torbox",
        )

    async def get_playback_link(
        self, torrent_id: str, file_index: int | None = None
    ) -> ResolveResponse:
        # A requested file (a season pack's episode, a collection's film) must
        # be served exactly: falling back to the whole-torrent request below
        # would play TorBox's first file instead (a pack's S01E01), so errors
        # propagate and playback retries.
        if file_index is not None:
            files = await self.list_files(torrent_id)
            if not 0 <= file_index < len(files):
                raise IndexError(
                    f"TorBox file index {file_index} out of range ({len(files)} files)"
                )
            return await self._file_link(torrent_id, files[file_index])

        # First try to get files - if it's already added
        try:
            files = await self.list_files(torrent_id)
            if files:
                return await self._file_link(torrent_id, files[0])
        except Exception as e:
            logger.warning(f"Error getting existing files: {e}, trying direct request")

        # If torrent not in user list or error, request download and get playback link
        url = f"{self._base}/torrents/requestdl"
        async with http_session(timeout=15) as client:
            resp = await client.get(
                url,
                headers=self._headers,
                params={"token": self.api_key, "torrent_id": torrent_id},
            )
            resp.raise_for_status()
            data = resp.json()

        return ResolveResponse(
            playback_url=data["data"],
            file_name="stream",
            provider="torbox",
        )
