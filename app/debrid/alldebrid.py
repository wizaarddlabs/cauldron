
"""
AllDebrid API client.
Docs: https://docs.alldebrid.com/
"""
import logging

from app.config import get_settings
from app.debrid.base import DebridClient
from app.http_client import http_session
from app.models import CacheStatus, ResolveResponse

logger = logging.getLogger(__name__)

settings = get_settings()
AGENT = "cauldron"

# magnet statusCode: 0-3 queued / downloading / compressing / uploading,
# 4 ready, 5 and up errors.
_READY = 4


def _flatten(entries, prefix: str = "") -> list[dict]:
    """
    Files of an AllDebrid v4.1 file tree, depth first, with their full path.
    A file is {n, s, l}; a folder is {n, e: [...]}, nested to any depth.
    """

    files: list[dict] = []

    for entry in entries or []:
        if isinstance(entry, str):
            # Older responses: a bare link.
            files.append({"name": entry, "link": entry, "size": None})
            continue

        if not isinstance(entry, dict):
            continue

        name = entry.get("n") or entry.get("name") or entry.get("filename") or ""
        path = f"{prefix}/{name}" if prefix and name else (name or prefix)

        if isinstance(entry.get("e"), list):
            files.extend(_flatten(entry["e"], path))
            continue

        link = entry.get("l") or entry.get("link")
        if link:
            files.append(
                {"name": path, "link": link, "size": entry.get("s") or entry.get("size")}
            )

    return files


class AllDebridClient(DebridClient):
    provider_name = "alldebrid"

    def __init__(self, api_key: str):
        super().__init__(api_key)
        self._base = settings.alldebrid_api_base
        self._params = {"agent": AGENT}
        self._headers = {"Authorization": f"Bearer {api_key}"}

    async def _magnets(self) -> list[dict]:
        """The account's magnets, each with its hash, id and statusCode."""

        async with http_session(timeout=15) as client:
            resp = await client.get(
                f"{self._base}/magnet/status", params=self._params, headers=self._headers
            )
            resp.raise_for_status()
            data = resp.json()

        magnets = (data.get("data") or {}).get("magnets") or []
        if isinstance(magnets, dict):
            magnets = list(magnets.values())
        return [m for m in magnets if isinstance(m, dict)]

    async def check_cache(self, info_hashes: list[str]) -> dict[str, CacheStatus]:
        """
        AllDebrid has no public instant-availability endpoint. Magnets already
        ready in the user's account play instantly; everything else is unknown.
        """

        if not info_hashes:
            return {}

        try:
            ready = {
                str(m.get("hash") or "").lower()
                for m in await self._magnets()
                if m.get("statusCode") == _READY
            }
        except Exception as exc:
            logger.warning("AllDebrid magnet list failed: %s", type(exc).__name__)
            ready = set()

        return {
            h: CacheStatus.CACHED if h.lower() in ready else CacheStatus.UNKNOWN
            for h in info_hashes
        }

    async def find_existing(self, info_hash: str) -> str | None:
        info_hash = info_hash.lower()
        for magnet in await self._magnets():
            status = magnet.get("statusCode")
            if (
                str(magnet.get("hash") or "").lower() == info_hash
                and isinstance(status, int)
                and status <= _READY
                and magnet.get("id") is not None
            ):
                return str(magnet["id"])
        return None

    async def add_magnet(self, magnet: str) -> str:
        # Use v4.1 magnet/upload endpoint
        url = f"{self._base}/magnet/upload"
        async with http_session(timeout=15) as client:
            resp = await client.get(url, params={**self._params, "magnets[]": [magnet]}, headers=self._headers)
            resp.raise_for_status()
            data = resp.json()
            magnet_info = data["data"]["magnets"][0]
            return str(magnet_info["id"])

    async def list_files(self, torrent_id: str) -> list[dict]:
        # Use v4.1 magnet/status endpoint (v4/magnet/status is deprecated)
        url = f"{self._base}/magnet/status"
        async with http_session(timeout=15) as client:
            resp = await client.get(url, params={**self._params, "id": torrent_id}, headers=self._headers)
            resp.raise_for_status()
            data = resp.json()

            # v4.1 structure: data.magnets.files for file list
            if data.get("status") == "success":
                magnet = data.get("data", {}).get("magnets", {})
                files = magnet.get("files") or []

                return _flatten(files)
            else:
                return []

    async def get_playback_link(
        self, torrent_id: str, file_index: int | None = None
    ) -> ResolveResponse:
        try:
            files = await self.list_files(torrent_id)
            if not files:
                raise RuntimeError("Torrent not yet ready on AllDebrid (still downloading?)")

            idx = file_index if file_index is not None and file_index < len(files) else 0
            chosen = files[idx]

            # v4.1 structure: files have link attribute
            link = chosen.get("link")
            if not link:
                raise RuntimeError("No download link available for this file")

            async with http_session(timeout=15) as client:
                resp = await client.get(
                    f"{self._base}/link/unlock", params={**self._params, "link": link}, headers=self._headers
                )
                resp.raise_for_status()
                unlocked = resp.json()["data"]

            return ResolveResponse(
                playback_url=unlocked["link"],
                file_name=unlocked.get("filename", chosen.get("filename")),
                provider="alldebrid",
            )
        except Exception as e:
            logger.warning(f"Error getting AllDebrid playback link: {e}, torrent may not be ready")
            raise
