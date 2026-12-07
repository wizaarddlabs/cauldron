"""Turn ranked torrent results into Stremio stream objects."""

import logging
from urllib.parse import parse_qs, urlsplit

from app.logging_utils import mask_config_id
from app.models import CacheStatus

logger = logging.getLogger(__name__)


def cache_status_label(status):
    if status == CacheStatus.CACHED:
        return "⚡ Cached"

    if status == CacheStatus.NOT_CACHED:
        return "⏳ Uncached"

    return "❔ Unknown"


def _aggregator_hints(indexer, seeders) -> dict:
    """
    Details for addon aggregators such as AIOStreams, which read them from
    ``behaviorHints`` rather than parsing the display text. Stremio ignores
    hints it does not know.
    """

    hints = {}

    if indexer:
        hints["indexer"] = str(indexer)

    if isinstance(seeders, int) and seeders >= 0:
        hints["seeders"] = seeders

    return hints


def build_stream(
    torrent,
    *,
    cache_status_map,
    has_debrid: bool,
    base_url: str,
    config: str,
    provider: str | None = None,
    provider_label: str | None = None,
    episode: tuple[int, int] | None = None,
    play_episode: tuple[int, int] | None = None,
    movie_year: int | None = None,
) -> dict | None:
    """
    Build one Stremio stream entry, or ``None`` if the torrent is unusable.

    With a debrid provider the stream points at Cauldron's playback
    endpoint; otherwise it is a plain P2P infoHash stream.

    ``provider`` routes playback through that specific provider (configs
    with several providers); ``cache_status_map`` must then be that
    provider's map. ``provider_label`` adds the provider's name to the
    stream so users can tell them apart.

    ``episode`` (season, episode) marks a season pack: playback then picks
    that episode's file from the pack. P2P gets a pack stream only when the
    scraper gave the file's index (``torrent.file_idx``).

    ``play_episode`` (season, episode) is the episode being watched, for any
    series stream: playback plays that episode's file even when the torrent
    turns out to hold more than its name says (scrapers such as Comet name a
    complete-series pack after the one episode file in it).

    ``movie_year`` marks a multi-film collection: playback then plays the
    film from that year rather than the collection's largest file.
    """

    file_idx = getattr(torrent, "file_idx", None)
    if not isinstance(file_idx, int) or isinstance(file_idx, bool):
        file_idx = None

    # P2P plays a pack's episode only when the scraper said which file it is.
    if episode is not None and not has_debrid and file_idx is None:
        return None

    # Private-tracker torrents can only come from a debrid cache: without the
    # tracker's passkey, P2P clients can't find any peers.
    if getattr(torrent, "private", False) and not has_debrid:
        return None

    info_hash = str(
        getattr(
            torrent,
            "info_hash",
            "",
        )
    ).lower()

    if not info_hash:
        logger.warning(
            "Skipping torrent without "
            "info hash: %s",
            getattr(
                torrent,
                "title",
                "unknown",
            ),
        )

        return None

    cache_status = (
        cache_status_map.get(
            info_hash,
            CacheStatus.UNKNOWN,
        )
    )

    cache_label = (
        cache_status_label(
            cache_status
        )
    )

    quality = getattr(
        torrent,
        "quality",
        None,
    )

    indexer = getattr(
        torrent,
        "indexer",
        None,
    )

    seeders = getattr(
        torrent,
        "seeders",
        None,
    )

    size_bytes = getattr(
        torrent,
        "size_bytes",
        None,
    )

    # -------------------------------------------------
    # STREAM NAME
    # -------------------------------------------------

    name_parts = [
        "🧙 Cauldron"
    ]

    if indexer:
        name_parts.append(
            str(indexer)
        )

    if quality:
        name_parts.append(
            str(quality)
        )

    if episode is not None:
        name_parts.append("📦 Pack")

    if has_debrid:
        if provider_label:
            name_parts.append(
                provider_label
            )

        name_parts.append(
            cache_label
        )
    else:
        name_parts.append(
            "P2P"
        )

    stream_name = (
        " • ".join(
            name_parts
        )
    )

    # -------------------------------------------------
    # STREAM TITLE
    # -------------------------------------------------

    title_parts = [
        str(
            getattr(
                torrent,
                "title",
                "Unknown",
            )
        )
    ]

    if quality:
        title_parts.append(
            f"Quality: {quality}"
        )

    if seeders is not None:
        title_parts.append(
            f"Seeds: {seeders}"
        )

    if size_bytes:
        try:
            size_gb = (
                float(size_bytes)
                / (1024 ** 3)
            )

            if size_gb >= 1:
                title_parts.append(
                    f"Size: "
                    f"{size_gb:.2f} GB"
                )

            else:
                size_mb = (
                    float(size_bytes)
                    / (1024 ** 2)
                )

                title_parts.append(
                    f"Size: "
                    f"{size_mb:.0f} MB"
                )

        except (
            TypeError,
            ValueError,
        ):
            pass

    if episode is not None:
        title_parts.append(
            f"Season pack: plays S{episode[0]:02d}E{episode[1]:02d}"
        )

    if has_debrid:
        title_parts.append(
            f"Cache: {cache_label}"
            + (f" ({provider_label})" if provider_label else "")
        )

    # -------------------------------------------------
    # PLAYBACK URL
    # -------------------------------------------------

    if has_debrid:
        stream_url = (
            f"{base_url}/{config}/playback/{provider}/{info_hash}"
            if provider
            else f"{base_url}/{config}/playback/{info_hash}"
        )

        wanted = episode or play_episode
        if wanted is not None:
            stream_url += f"?season={wanted[0]}&episode={wanted[1]}"
        elif movie_year is not None:
            stream_url += f"?year={movie_year}"

        stream_data = {
            "name": stream_name,
            "title": "\n".join(
                title_parts
            ),
            "url": stream_url,
            "behaviorHints": {
                # Stremio's "next episode" autoplay picks the stream with the
                # same group: per provider, so it keeps the same debrid
                # service, and per pack, so it stays in the season pack
                # being watched (already on the service, so it starts fast).
                "bingeGroup": (
                    (f"cauldron-{provider}" if provider else "cauldron")
                    + (f"-pack-{info_hash}" if episode is not None else "")
                ),
                **_aggregator_hints(indexer, seeders),
                # The provider names match AIOStreams' service IDs.
                **(
                    {
                        "service": provider,
                        "cached": cache_status == CacheStatus.CACHED,
                    }
                    if provider
                    else {}
                ),
            },
        }

        logger.debug(
            "Playback URL: %s",
            stream_url.replace(
                config,
                mask_config_id(config),
            ),
        )

    else:
        magnet = getattr(
            torrent,
            "magnet",
            None,
        )

        stream_data = {
            "name": stream_name,
            "title": "\n".join(
                title_parts
            ),
            "infoHash": info_hash,
            # Which file to play: without it Stremio plays the largest, which
            # in a pack listed under an episode's name is another episode.
            **({"fileIdx": file_idx} if file_idx is not None else {}),
            "sources": stremio_sources(info_hash, magnet),
            "behaviorHints": {
                "bingeGroup": (
                    "cauldron"
                ),
                **_aggregator_hints(indexer, seeders),
            },
        }

    return stream_data


_MAX_TRACKERS = 30

# Added to every P2P stream so torrents whose magnet carries no trackers
# (Zilean/DMM results) still find peers quickly, not only through DHT.
_PUBLIC_TRACKERS = (
    "udp://tracker.opentrackr.org:1337/announce",
    "udp://open.demonii.com:1337/announce",
    "udp://open.stealth.si:80/announce",
    "udp://tracker.torrent.eu.org:451/announce",
    "udp://exodus.desync.com:6969/announce",
)


def stremio_sources(info_hash: str, magnet: str | None) -> list[str]:
    """
    Peer sources for a P2P stream in Stremio's format: ``dht:<hash>`` plus
    ``tracker:<url>`` for each tracker in the magnet and a few public ones. When a stream lists
    sources, Stremio's streaming server uses only those, so they must be in
    this form: a raw magnet URI is ignored and leaves the torrent with no way
    to find peers.
    """

    sources = [f"dht:{info_hash}"]
    seen: set[str] = set()

    try:
        query = urlsplit(str(magnet or "")).query
        trackers = parse_qs(query).get("tr", []) if str(magnet or "").startswith("magnet:") else []
    except ValueError:
        trackers = []

    for tracker in [*trackers, *_PUBLIC_TRACKERS]:
        tracker = tracker.strip()
        if not tracker.startswith(("udp://", "http://", "https://", "ws://", "wss://")):
            continue
        if tracker in seen:
            continue
        seen.add(tracker)
        sources.append(f"tracker:{tracker}")
        if len(seen) >= _MAX_TRACKERS:
            break

    return sources
