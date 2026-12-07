import asyncio
import logging
import time

from app import stats
from app.cache.store import cache_get, cache_set
from app.config import get_settings
from app.debrid.torrin import TorrinClient
from app.localized_titles import localized_title
from app.models import TorrentResult
from app.ranking.preferences import RankingPreferences
from app.ranking.scorer import rank_results
from app.scrapers.base import Scraper
from app.scrapers.comet import CometScraper
from app.scrapers.mediafusion import MediaFusionScraper
from app.scrapers.prowlarr import ProwlarrScraper
from app.scrapers.public_scraper import PublicScraper
from app.scrapers.title_matching import result_matches_request

logger = logging.getLogger(__name__)
settings = get_settings()


_SCRAPERS: list[Scraper] = [
    PublicScraper(),
    CometScraper(),
    MediaFusionScraper(),
    ProwlarrScraper(),
]


# ---------------------------------------------------------
# SAFE SCRAPER
# ---------------------------------------------------------


async def _safe_search(
    scraper: Scraper,
    query: str,
    imdb_id: str | None,
    season: str | None = None,
    episode: str | None = None,
    media_type: str | None = None,
) -> list[TorrentResult]:
    started_at = time.perf_counter()
    try:
        results = await asyncio.wait_for(
            scraper.search(
                query,
                imdb_id=imdb_id,
                season=season,
                episode=episode,
                media_type=media_type,
            ),
            timeout=settings.scrape_timeout_seconds,
        )

        logger.info(
            "%s returned %d raw results for %r in %.2fs",
            scraper.name,
            len(results),
            query,
            time.perf_counter() - started_at,
        )
        stats.record_source(scraper.name, time.perf_counter() - started_at, len(results))

        return results

    except TimeoutError:
        logger.warning(
            "Scraper %s timed out after %.2fs for %r",
            scraper.name,
            time.perf_counter() - started_at,
            query,
        )
        stats.record_source(scraper.name, time.perf_counter() - started_at, None)
        return []
    except Exception as exc:
        logger.warning(
            "Scraper %s failed after %.2fs (%s)",
            scraper.name,
            time.perf_counter() - started_at,
            type(exc).__name__,
        )
        stats.record_source(scraper.name, time.perf_counter() - started_at, None)

        return []


async def _safe_torrin_account_search(api_key: str) -> list[TorrentResult]:
    started_at = time.perf_counter()
    try:
        results = await asyncio.wait_for(
            TorrinClient(api_key).search_account(),
            timeout=settings.scrape_timeout_seconds,
        )
        logger.info(
            "Torrin account search returned %d results in %.2fs",
            len(results),
            time.perf_counter() - started_at,
        )
        return results
    except TimeoutError:
        logger.warning(
            "Torrin account search timed out after %.2fs",
            time.perf_counter() - started_at,
        )
    except Exception as exc:
        logger.warning(
            "Torrin account search failed after %.2fs (%s)",
            time.perf_counter() - started_at,
            type(exc).__name__,
        )

    return []



# ---------------------------------------------------------
# SOURCES, EARLY REPLY AND RESULT CACHE
# ---------------------------------------------------------

# Background completions in flight (kept referenced so they aren't
# garbage-collected before they finish).
_background: set[asyncio.Task] = set()

# Searches currently running, by request. A second identical request that
# arrives while the first is still running joins the same source tasks
# instead of querying every site again.
_inflight: dict[tuple, list[tuple[str, asyncio.Task]]] = {}


def _shared_jobs(
    query: str,
    imdb_id: str | None,
    season: str | None,
    episode: str | None,
    media_type: str | None,
) -> tuple[list[tuple[str, asyncio.Task]], bool]:
    """
    Return the source tasks for this search and whether this call started
    them. Identical searches running at the same time share one set.
    """

    flight_key = (query, imdb_id, media_type, season, episode)
    jobs = _inflight.get(flight_key)
    if jobs is not None:
        logger.info("Joining identical search already in progress")
        return jobs, False

    jobs = _source_jobs(query, imdb_id, season, episode, media_type)
    _inflight[flight_key] = jobs

    def release(_):
        if _inflight.get(flight_key) is jobs:
            del _inflight[flight_key]

    waiter = asyncio.ensure_future(
        asyncio.gather(*(task for _, task in jobs), return_exceptions=True)
    )
    _background.add(waiter)
    waiter.add_done_callback(_background.discard)
    waiter.add_done_callback(release)
    return jobs, True


def _source_jobs(
    query: str,
    imdb_id: str | None,
    season: str | None,
    episode: str | None,
    media_type: str | None,
) -> list[tuple[str, asyncio.Task]]:
    """
    One running task per source. Public sites are separate sources, so a
    slow site (Nyaa, say) doesn't hold back fast ones (Zilean, TPB, EZTV).
    """

    jobs: list[tuple[str, asyncio.Task]] = []

    for scraper in _SCRAPERS:
        if isinstance(scraper, PublicScraper):
            for name, search in scraper.site_searches(
                query,
                imdb_id=imdb_id,
                season=season,
                episode=episode,
                media_type=media_type,
            ):
                jobs.append((name, asyncio.ensure_future(_timed(name, query, search))))
        else:
            jobs.append((
                scraper.name,
                asyncio.ensure_future(
                    _safe_search(scraper, query, imdb_id, season, episode, media_type)
                ),
            ))

    return jobs


async def _timed(name: str, query: str, search) -> list[TorrentResult]:
    """Log a public site's result count and time like other sources."""

    started_at = time.perf_counter()
    try:
        results = await search
    except Exception as exc:
        logger.warning("Source %s failed (%s)", name, type(exc).__name__)
        stats.record_source(name, time.perf_counter() - started_at, None)
        return []

    logger.info(
        "%s returned %d raw results for %r in %.2fs",
        name,
        len(results),
        query,
        time.perf_counter() - started_at,
    )
    stats.record_source(name, time.perf_counter() - started_at, len(results))
    return results


async def _wait_soft(
    jobs: list[tuple[str, asyncio.Task]],
    usable,
) -> tuple[list[list[TorrentResult]], list[tuple[str, asyncio.Task]]]:
    """
    Wait until the soft deadline has passed and the finished sources hold
    results that pass the title filter (``usable``), or until every source
    is done. Returns the finished sources' result lists and the sources
    still running.
    """

    loop = asyncio.get_running_loop()
    soft_deadline = loop.time() + settings.search_soft_timeout_seconds
    pending = dict(jobs)

    while pending:
        remaining = soft_deadline - loop.time()
        if remaining <= 0 and usable(
            [task.result() for name, task in jobs if name not in pending]
        ):
            break

        done, _ = await asyncio.wait(
            set(pending.values()),
            timeout=remaining if remaining > 0 else None,
            return_when=asyncio.FIRST_COMPLETED if remaining <= 0 else asyncio.ALL_COMPLETED,
        )

        for name, task in list(pending.items()):
            if task in done:
                del pending[name]

    done_lists = [task.result() for name, task in jobs if name not in pending]
    return done_lists, list(pending.items())


def _complete_in_background(key, done_lists, pending, finish) -> None:
    """Let slow sources finish, then cache the complete result set."""

    async def complete():
        rest = await asyncio.gather(*(task for _, task in pending))
        full = finish(done_lists + list(rest))
        logger.info(
            "Background search finished (%s): %d results",
            ", ".join(sorted(name for name, _ in pending)),
            len(full),
        )
        if key:
            await _store_results(key, full)

    task = asyncio.ensure_future(complete())
    _background.add(task)
    task.add_done_callback(_background.discard)


def _add_new(results: list[TorrentResult], extra: list[TorrentResult]) -> list[TorrentResult]:
    """``results`` plus the ``extra`` results whose info hash is new."""

    seen = {result.info_hash for result in results}
    added = [result for result in extra if result.info_hash not in seen]
    if added:
        logger.info("Italian search added %d results", len(added))
    return [*results, *added]


async def _italian_results(
    task: asyncio.Task, *, wait: bool, deadline: float
) -> list[TorrentResult]:
    """
    The Italian search's results. For Stremio (``wait``) only up to the soft
    timeout: past that it keeps running in the background and fills its
    cache for the next request.
    """

    if not wait:
        try:
            return await task
        except Exception:
            return []

    _background.add(task)
    task.add_done_callback(_background.discard)
    try:
        remaining = max(0.5, deadline - asyncio.get_running_loop().time())
        return await asyncio.wait_for(asyncio.shield(task), timeout=remaining)
    except TimeoutError:
        logger.info("Italian search still running; replying without it")
        return []
    except Exception:
        return []


async def _italian_search(
    query: str,
    imdb_id: str | None,
    season: str | None,
    episode: str | None,
    media_type: str | None,
    aliases: list | None,
    year: int | None,
) -> list[TorrentResult]:
    """IlCorsaroNero, plus Knaben / UIndex by the Italian title."""

    base_key = _stream_cache_key(media_type, imdb_id, season, episode)
    key = f"it:{base_key}" if base_key else None
    if key:
        cached = await _cached_results(key)
        if cached is not None:
            logger.info("ITALIAN SEARCH CACHE HIT: %d results", len(cached))
            return cached

    try:
        it_title = await localized_title(imdb_id, "it")
    except Exception:
        it_title = None

    differs = bool(it_title) and it_title.casefold() != query.casefold()
    titles = list(dict.fromkeys([t for t in (it_title, query) if t]))

    public = next((s for s in _SCRAPERS if isinstance(s, PublicScraper)), None)
    if public is None:
        return []

    searches = public.italian_searches(
        titles,
        season=season,
        episode=episode,
        media_type=media_type,
        extra_title=it_title if differs else None,
    )
    if not searches:
        return []

    lists = await asyncio.gather(
        *(_timed(f"{name} (it)", query, search) for name, search in searches)
    )
    names = [*(aliases or []), *([it_title] if it_title else [])]
    results = _filter_and_merge(
        list(lists), query, media_type, season, episode, aliases=names, year=year
    )
    if key:
        await _store_results(key, results)
    return results


def _stream_cache_key(media_type, imdb_id, season, episode) -> str | None:
    if not imdb_id:
        return None
    return f"streams:v1:{media_type}:{imdb_id}:{season or ''}:{episode or ''}"


async def _cached_results(key: str) -> list[TorrentResult] | None:
    try:
        cached = await cache_get(key)
    except Exception as exc:
        logger.debug("Search cache read failed: %s", exc)
        return None

    if not isinstance(cached, list):
        return None

    try:
        return [TorrentResult(**item) for item in cached]
    except Exception:
        return None


async def _store_results(key: str, results: list[TorrentResult]) -> None:
    try:
        await cache_set(
            key,
            [result.model_dump(mode="json") for result in results],
            settings.cache_ttl_stream_search
            if results
            else settings.cache_ttl_stream_search_empty,
        )
    except Exception as exc:
        logger.debug("Search cache write failed: %s", exc)


def _filter_and_merge(
    results_lists: list[list[TorrentResult]],
    query: str,
    media_type: str | None,
    season: str | None,
    episode: str | None,
    *,
    aliases: list | None = None,
    year: int | None = None,
    log: bool = True,
) -> list[TorrentResult]:
    """Keep results for the requested title / episode, one per info hash."""

    raw_count = sum(len(results) for results in results_lists)

    filtered_results: list[TorrentResult] = [
        result
        for results in results_lists
        for result in results
        if result_matches_request(
            result,
            query,
            media_type,
            season,
            episode,
            aliases=aliases,
            year=year,
        )
    ]

    if log:
        logger.info(
            "TITLE FILTER: %d -> %d results",
            raw_count,
            len(filtered_results),
        )

    merged: dict[str, TorrentResult] = {}

    for result in filtered_results:
        info_hash = str(getattr(result, "info_hash", "") or "").lower()

        # Results without an info hash cannot safely be
        # deduplicated, but should still be retained.
        unique_key = (
            info_hash
            or f"nohash:{getattr(result, 'title', '')}:{getattr(result, 'magnet', '')}"
        )

        existing = merged.get(unique_key)

        if existing is None:
            merged[unique_key] = result
            continue

        # A completed Torrin account job is directly playable for this user.
        # Keep that representation if the same hash also came from a public
        # indexer, so its account availability is not lost.
        if (
            getattr(result, "source", "") == "torrin-account"
            or getattr(existing, "source", "") == "torrin-account"
        ):
            if getattr(result, "source", "") == "torrin-account":
                merged[unique_key] = result
            continue

        # Keep the result with more seeders.
        if (getattr(result, "seeders", None) or 0) > (getattr(existing, "seeders", None) or 0):
            merged[unique_key], result, existing = result, existing, result

        # Keep the file index (which file of a pack is this episode) whichever
        # copy won: P2P needs it to play the right file.
        kept = merged[unique_key]
        if getattr(kept, "file_idx", None) is None and getattr(result, "file_idx", None) is not None:
            kept.file_idx = result.file_idx

    return list(merged.values())


# ---------------------------------------------------------
# AGGREGATOR
# ---------------------------------------------------------


async def search_all(
    query: str,
    *,
    imdb_id: str | None = None,
    season: str | None = None,
    episode: str | None = None,
    media_type: str | None = None,
    preferences: RankingPreferences | None = None,
    account_provider: str | None = None,
    account_api_key: str | None = None,
    year: int | None = None,
    aliases: list | None = None,
    fast: bool = False,
    usable=None,
    italian: bool = False,
) -> list[TorrentResult]:
    """
    Search every source, filter to the requested title / episode and merge.

    ``fast`` (used for Stremio streams) answers from a short-lived cache
    when it can, and otherwise replies once ``SEARCH_SOFT_TIMEOUT_SECONDS``
    have passed and at least one source has answered. Sources still running
    then finish in the background and the complete result set is cached for
    the next request. Without ``fast`` every source is awaited.

    ``usable`` (a result -> bool check, such as the caller's episode filter)
    narrows what counts as enough to reply early: at least one finished
    result must pass it, so a reply isn't sent with results the caller
    would discard anyway.

    A user's own Torrin account results are never cached: the cache is
    shared by everyone requesting the same title.

    ``italian`` adds the Italian-only search (IlCorsaroNero, plus Knaben and
    UIndex by the Italian title from Wikidata). It has its own cache, and
    its results are added to the shared ones.
    """

    logger.info(
        "=== AGGREGATOR SEARCH === query=%r imdb=%r type=%r S%sE%s",
        query,
        imdb_id,
        media_type,
        season,
        episode,
    )

    account_task = (
        asyncio.ensure_future(_safe_torrin_account_search(account_api_key))
        if account_provider == "torrin" and account_api_key
        else None
    )

    started_at = asyncio.get_running_loop().time()
    italian_task = (
        asyncio.ensure_future(
            _italian_search(query, imdb_id, season, episode, media_type, aliases, year)
        )
        if italian
        else None
    )

    def finish(lists: list[list[TorrentResult]], log: bool = True) -> list[TorrentResult]:
        return _filter_and_merge(
            lists, query, media_type, season, episode, aliases=aliases, year=year, log=log
        )

    key = _stream_cache_key(media_type, imdb_id, season, episode) if fast else None
    shared: list[TorrentResult] | None = await _cached_results(key) if key else None

    if shared is not None:
        logger.info("SEARCH CACHE HIT: %d results", len(shared))
    else:
        jobs, started = _shared_jobs(query, imdb_id, season, episode, media_type)

        if fast:
            def enough(lists: list[list[TorrentResult]]) -> bool:
                found = finish(lists, log=False)
                if usable is not None:
                    return any(usable(result) for result in found)
                return bool(found)

            done_lists, pending = await _wait_soft(jobs, enough)
            shared = finish(done_lists)

            if pending:
                logger.info(
                    "Replying with %d results; still waiting on: %s",
                    len(shared),
                    ", ".join(sorted(name for name, _ in pending)),
                )
                # Only the search that started the sources caches the
                # complete set; a joined search would just repeat it.
                if started:
                    _complete_in_background(key, done_lists, pending, finish)
            elif key and started:
                await _store_results(key, shared)
        else:
            shared = finish(list(await asyncio.gather(*(job for _, job in jobs))))

    results = finish([await account_task, shared]) if account_task is not None else shared

    if italian_task is not None:
        results = _add_new(results, await _italian_results(
            italian_task,
            wait=fast,
            # Counted from the start of the search: it ran alongside the
            # shared sources, so it shouldn't add its own full wait.
            deadline=started_at + settings.search_soft_timeout_seconds,
        ))

    logger.info(
        "AFTER DEDUPLICATION: %d results",
        len(results),
    )

    # -----------------------------------------------------
    # RANKING
    # -----------------------------------------------------

    if preferences:
        results = rank_results(
            results,
            preferences,
        )
    else:
        results = sorted(
            results,
            key=lambda r: getattr(
                r,
                "seeders",
                0,
            )
            or 0,
            reverse=True,
        )

    logger.info(
        "FINAL AGGREGATOR RESULTS: %d",
        len(results),
    )

    return results
