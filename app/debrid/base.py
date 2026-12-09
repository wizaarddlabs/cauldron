"""
Abstract interface every debrid provider client must implement.

Adding a new provider = subclass this and implement the four methods.
"""
import asyncio
import logging
from abc import ABC, abstractmethod
from pathlib import PurePosixPath

from app.models import CacheStatus, ResolveResponse
from app.season_packs import names_an_episode, pick_episode_file, pick_main_file, video_files

logger = logging.getLogger(__name__)


async def check_in_batches(
    info_hashes: list[str],
    batch_size: int,
    check_batch,
    provider: str,
) -> dict[str, CacheStatus]:
    """
    Run ``check_batch`` on slices of ``info_hashes`` concurrently and merge
    the results. Providers that put every hash in the URL reject long lists
    (HTTP 414); a batch that fails marks only its own hashes as unknown.
    """

    batches = [
        info_hashes[i:i + batch_size] for i in range(0, len(info_hashes), batch_size)
    ]
    results = await asyncio.gather(
        *(check_batch(batch) for batch in batches), return_exceptions=True
    )

    combined: dict[str, CacheStatus] = {}
    for batch, result in zip(batches, results, strict=True):
        if isinstance(result, BaseException):
            logger.warning(
                "%s cache check failed for %d hashes (%s)",
                provider,
                len(batch),
                getattr(getattr(result, "response", None), "status_code", None)
                or type(result).__name__,
            )
            combined.update({h: CacheStatus.UNKNOWN for h in batch})
        else:
            combined.update(result)
    return combined


class EpisodeNotInPack(LookupError):
    """The torrent's files are listed, but none is the requested episode."""


class NoVideoFile(LookupError):
    """The torrent's files are listed, and none of them is a video."""


def file_entry(file: dict) -> tuple[str, int | None]:
    """(path or name, size in bytes) of one provider file record."""

    name = (
        file.get("path")
        or file.get("name")
        or file.get("filename")
        or file.get("short_name")
        or file.get("n")
        or ""
    )
    size = file.get("bytes") or file.get("size") or file.get("s")

    try:
        size = int(size) if size is not None else None
    except (TypeError, ValueError):
        size = None

    return str(name), size


class DebridClient(ABC):
    """Common contract for all debrid service integrations."""

    provider_name: str

    # Set when the provider refused the API key (invalid or expired), so the
    # user can be told instead of just seeing no cached streams.
    key_rejected: bool = False

    def __init__(self, api_key: str):
        self.api_key = api_key

    @abstractmethod
    async def check_cache(self, info_hashes: list[str]) -> dict[str, CacheStatus]:
        """
        Given a list of torrent info hashes, return which ones are already
        cached on the debrid provider's servers (instant playback, no
        waiting for a real download).
        """
        raise NotImplementedError

    @abstractmethod
    async def add_magnet(self, magnet: str) -> str:
        """Add a magnet link to the user's debrid account. Returns a torrent/item ID."""
        raise NotImplementedError

    @abstractmethod
    async def list_files(self, torrent_id: str) -> list[dict]:
        """List playable files within an added torrent."""
        raise NotImplementedError

    @abstractmethod
    async def get_playback_link(
        self, torrent_id: str, file_index: int | None = None
    ) -> ResolveResponse:
        """Resolve a direct, unrestricted streaming/download link for a file."""
        raise NotImplementedError

    async def download_status(self, torrent_id: str) -> str | None:
        """
        How far a torrent that isn't ready yet has got, such as
        "downloading (37%)"; None when it has finished or the provider can't
        tell. Lets playback stop waiting on a torrent that isn't cached.
        """

        return None

    async def find_existing(self, info_hash: str) -> str | None:
        """
        ID of a usable torrent with this hash already in the user's account,
        so playback reuses it instead of adding a duplicate. None if absent
        or the provider can't tell.
        """

        return None

    async def playable_files(self, torrent_id: str) -> list[tuple[str, int | None]]:
        """
        The files ``get_playback_link``'s ``file_index`` counts, in that
        order, as (path or name, size). Providers whose index doesn't follow
        ``list_files`` override this.
        """

        return [file_entry(f) for f in await self.list_files(torrent_id) if isinstance(f, dict)]

    async def get_main_playback_link(
        self, torrent_id: str, year: int | None = None
    ) -> ResolveResponse:
        """
        Playback link for a movie or single-episode torrent: its largest
        video file, not whatever file the provider lists first (often a .txt,
        .nfo or .md5). Errors and an empty file list propagate so playback
        retries once the torrent is listed, as for season packs, instead of
        falling back to the first file. A torrent whose files all have
        non-video extensions (a fake release carrying an .exe) raises
        NoVideoFile. Uses the provider's default only when some file name has
        no extension to judge by.
        """

        files = await self.playable_files(torrent_id)

        if not files:
            raise RuntimeError("Torrent files not listed yet (still adding?)")

        index = pick_main_file(files, year=year)

        if index is None and all(PurePosixPath(str(name).lower()).suffix for name, _ in files):
            names = ", ".join(PurePosixPath(str(name)).name for name, _ in files[:3])
            raise NoVideoFile(f"no video file among this torrent's {len(files)} files ({names})")

        return await self.get_playback_link(torrent_id, file_index=index)

    async def get_episode_playback_link(
        self, torrent_id: str, season: int, episode: int
    ) -> ResolveResponse:
        """
        Playback link for one episode's file: inside a season pack, or a
        torrent named after one episode that may still be a pack. A torrent
        with a single video plays it whatever its file is called.
        """

        files = await self.playable_files(torrent_id)

        if not files:
            raise RuntimeError("Torrent files not listed yet (still adding?)")

        index = pick_episode_file(files, season, episode)

        if index is None:
            # A single-episode torrent whose file isn't named after any
            # episode ("video.mkv"): its only video is the episode. One named
            # after another episode is the wrong torrent, never played.
            videos = video_files(files)
            if len(videos) == 1 and not names_an_episode(files[videos[0]][0]):
                index = videos[0]

        if index is None:
            raise EpisodeNotInPack(
                f"S{season:02d}E{episode:02d} is not in this torrent's {len(files)} files"
            )

        return await self.get_playback_link(torrent_id, file_index=index)
