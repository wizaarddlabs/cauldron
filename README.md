# 🧙🏻‍♂️ Cauldron

**A modular, open-source torrent & debrid aggregation engine for Stremio.**

[![Join the Discord](https://img.shields.io/badge/Discord-Join%20the%20community-5865F2?logo=discord&logoColor=white)](https://discord.gg/4VCWA3GnE)
[![Support on Ko-fi](https://img.shields.io/badge/Ko--fi-Support%20Cauldron-ff5e5b?logo=ko-fi&logoColor=white)](https://ko-fi.com/wizaardd)

Cauldron searches multiple torrent sources, validates results against the requested movie or series, checks cache availability where supported, ranks results according to user preferences, and resolves selected torrents through a configured debrid provider.

Cauldron can be used as:

* A **Stremio addon** — generate a personal addon URL containing your provider configuration and install it directly into Stremio.
* A **standalone REST API** — use `/api/search`, `/api/availability`, and `/api/resolve` from your own applications, scripts, or frontend.
* A **modular aggregation engine** — add torrent sources, debrid providers, cache providers, and ranking behavior without changing the core application.

---

## How It Works

```text
                         ┌─────────────────────┐
                         │      Stremio        │
                         │     / Your App      │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │    Cauldron API     │
                         │      FastAPI        │
                         └──────────┬──────────┘
                                    │
                  ┌─────────────────┼─────────────────┐
                  │                                   │
                  ▼                                   ▼
          Public Scrapers      Mediafusion          Zilean
          TPB / 1337x /             &              Optional
          YTS / Nyaa /            Comet              │
          EZTV / etc.                                │
                  │                                  │
                  └─────────────────┼────────────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │  Title / Episode    │
                         │      Filtering      │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │   Deduplication     │
                         │     by InfoHash     │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │ Cache Availability  │
                         │  where supported    │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │ User-Selected       │
                         │      Sorting        │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │   Debrid Provider   │
                         │ RD / AD / PM / TB   │
                         └──────────┬──────────┘
                                    │
                                    ▼
                         ┌─────────────────────┐
                         │ Direct Playback URL │
                         └─────────────────────┘
```

---

# Features

### 🔎 Multi-source torrent aggregation

Cauldron can search multiple public and API-backed torrent sources concurrently.

Current sources include:

* The Pirate Bay
* 1337x
* YTS
* Nyaa
* EZTV
* Bitsearch
* Knaben
* UIndex
* IlCorsaroNero *(for users whose languages include Italian)*
* Zilean *(optional/self-hosted)*

The scraper architecture is modular, so additional sources can be added without changing the API layer.

### 🎯 Strict result validation

Public torrent indexes frequently return results that are only loosely related to the requested title.

Cauldron therefore applies a strict validation layer after scraping.

For movies, Cauldron validates:

* The requested title starts the release title.
* Numbered sequels are rejected when they do not match the requested movie.
* Unrelated titles containing the requested title are rejected.
* Release metadata is tolerated after the title.
* The release year must be within one year of the catalogue year, so
  *Blade Runner 2049* isn't returned for *Blade Runner* (1982).

For series, Cauldron validates:

* The requested series title starts the release title.
* Season/episode information is validated.
* `S01E01`, `S1E1`, `1x01`, and similar formats are supported.
* Unrelated titles containing the requested title are rejected.
* Season packs (`S03`, `Season 3`, `S01-S03`, `Complete Series`) for the
  requested season are shown when **Allow season packs** is on. With a
  debrid provider, playback picks the requested episode's file out of the
  pack (`S03E05`, `3x05`, or `E05` inside a season folder); samples and
  extras are skipped. P2P streams skip packs, since Stremio would play an
  arbitrary file.

For example, a request for:

```text
Cars
```

will not incorrectly return:

```text
Counting Cars
Project Cars
Classic Cars
Used Cars
Cars 2
Cars 3
```

Likewise, a request for a specific series episode will not accept a release for another episode simply because the show title matches.

---

# Concurrent Scraping

**Fast replies for Stremio.** Every source, and each public site separately,
runs at the same time. Cauldron replies to Stremio after
`SEARCH_SOFT_TIMEOUT_SECONDS` (default 4.5) as soon as the sources that have
answered include results for the requested title. Slower sources (often
Prowlarr or a rate-limited site) keep running in the background, and the
complete result set is cached for 30 minutes per title and episode
(`CACHE_TTL_STREAM_SEARCH`), so the next request for it — from anyone — is
answered from the cache with everything. A search that found nothing is only
cached for 5 minutes (`CACHE_TTL_STREAM_SEARCH_EMPTY`), so a new episode
appears soon after its first release does. If nothing usable has arrived by the
deadline, Cauldron keeps waiting, up to `SCRAPE_TIMEOUT_SECONDS` per source.
Debrid cache status is always checked live, and results from a user's own
Torrin account are never put in the shared cache. The REST `/search` API
still waits for every source.

Registered scrapers are queried concurrently.

```python
tasks = [
    _safe_search(
        scraper,
        query,
        imdb_id,
        season,
        episode,
        media_type,
    )
    for scraper in _SCRAPERS
]

results_per_scraper = await asyncio.gather(*tasks)
```

A failure in one scraper does not prevent the remaining sources from returning results.

Each scraper is isolated through a safe wrapper that logs failures and returns an empty result set instead of taking down the entire search.

--

# Result Deduplication

After all scrapers finish, Cauldron deduplicates results using the torrent's info hash.

```text
Scraper A ──┐
Scraper B ──┼──► Filter ──► Deduplicate ──► Sort
Torrin ─────┘
```

If the same info hash is returned by multiple sources, Cauldron keeps a single result.

When duplicate results have different seeder counts, the version with the greater number of seeders is retained.

Results without an info hash are retained using a fallback key based on their title and magnet.

---

# Cache Checking

Cauldron can associate torrent results with cache availability where a cache-checking service or provider supports it.

Cache information is exposed to the Stremio result as:

```text
⚡ Cached
```

or:

```text
⏳ Uncached
```

or, when the provider can't tell:

```text
❔ Unknown
```

Real-Debrid and AllDebrid have no public endpoint for asking whether a torrent
is cached. For them, torrents already ready in the user's own account show as
**⚡ Cached** and everything else as **❔ Unknown**. **Cached only** removes the
torrents a provider reports as uncached and keeps the unknown ones, so it
doesn't empty the list for these providers.

At playback, a torrent already in the account is reused instead of added
again, so replays don't fill the account with duplicates.

Cache checking is intentionally treated as separate from debrid resolution.

This is important because not every debrid provider exposes a native torrent cache-check endpoint.

Cauldron can therefore use external/community cache information where available without assuming that every debrid provider supports direct cache queries.

Cache status is also available to the sorting system.

---

# User-Controlled Sorting

Cauldron's sorting system is **priority-based**.

The order selected by the user determines the order of importance.

For example:

```text
Cache Status
Resolution
Seeders
Quality Score
Size
```

means:

1. Cached results come first.
2. Within the same cache status, higher resolution comes first.
3. Within the same resolution, results with more seeders come first.
4. Quality score is then used as a tiebreaker.
5. Size is used as the final tiebreaker.

This is **not** an arbitrary weighted score.

The selected criteria are evaluated lexicographically in the exact order provided by the UI.

For example:

```text
["cached", "resolution", "seeders", "quality", "size"]
```

produces a priority tuple equivalent to:

```text
Cached
  ↓
Resolution
  ↓
Seeders
  ↓
Quality
  ↓
Size
```

Therefore a cached 1080p release with 325 seeds will rank above an uncached 1080p release with 2,369 seeds when **Cache Status** is the first selected criterion.

If the user instead chooses:

```text
["resolution", "seeders", "cached"]
```

then resolution is the primary criterion, seeders are the secondary criterion, and cache status is only used after those.

This allows the Stremio configuration UI to directly control result ordering.

### Supported sorting criteria

* **Cache Status**
* **Resolution**
* **Seeders**
* **Quality Score**
* **Size**
* **Leechers**
* **Language** — releases in your preferred languages first

Aliases such as `cache`, `cached`, `cache_status`, and `Cache Status` are normalized internally.

---

# Anime (Kitsu IDs)

Stremio anime catalogs such as Anime Kitsu identify shows by Kitsu ID
(`kitsu:46474:5` is episode 5 of Frieren) rather than IMDb ID. Cauldron
looks the ID up on Kitsu's API for every title it lists (English, romaji,
abbreviations) and searches Nyaa, the public sites, Prowlarr and Comet for
the episode.

* Releases are matched however anime groups name them:
  `[SubsPlease] Sousou no Frieren - 05 (1080p)`, `Frieren S01E05`,
  `[Erai-raws] Shingeki no Kyojin Season 2 - 05`. A leading `[Group]` tag is
  ignored.
* Kitsu lists each season as its own show, numbering episodes from 1. For an
  entry titled "Season 2" (or "2nd Season", "S2"), only releases naming that
  season match; a bare `- 05` is taken as the first season's.
* Season packs and batches play the requested episode's file, as for other
  series.

Set `KITSU_API_BASE` to use another Kitsu API address
(default `https://kitsu.app/api/edge`).

---

# Supported Debrid Providers

Cauldron currently supports:

* Real-Debrid
* AllDebrid
* Premiumize
* TorBox
* Torrin
* Offcloud

Adding another provider requires implementing the `DebridClient` interface in:

```text
app/debrid/base.py
```

and registering the provider in:

```text
app/debrid/factory.py
```

---

# Quick Start — Docker

```bash
git clone <your-repo-url>
cd cauldron

cp .env.example .env

docker compose up -d
```

The API will be available at:

```text
http://localhost:8000
```

The default stack runs the published image
`ghcr.io/wizaarddlabs/cauldron` (linux/amd64 and linux/arm64) and Redis. `CAULDRON_VERSION` in
`.env` picks the tag (`latest` follows `main`; pin e.g. `0.5.1`). Update with
`docker compose pull app && docker compose up -d`, or build this checkout
instead with `docker compose up -d --build`.

The app is published on
`127.0.0.1:8000`; change this with `CAULDRON_BIND` / `CAULDRON_PORT` in `.env`,
and set `ADDON_URL` to the address Stremio will use.

The optional Zilean + PostgreSQL services start with the `full` profile
(`docker compose --profile full up -d`, or `COMPOSE_PROFILES=full` in `.env`).

Host-specific settings (extra networks, a different port) belong in a gitignored `docker-compose.override.yml`; see
`docker-compose.override.example.yml` and [DEPLOYMENT.md](DEPLOYMENT.md).

The container runs as an unprivileged `cauldron` user. On start-up it takes
ownership of its own files in `/data` (`cauldron.db`, `cauldron.key`,
`ranking_preferences.json`), so existing root-owned data keeps working.

---

# Installing as a Stremio Addon

Open your Cauldron instance in a browser and fill in the setup page:

1. Choose a **debrid provider** and paste its API key, or leave it on
   **None (direct P2P streams)** to stream torrents directly without a debrid
   service. Use **Add another provider** to add backups, highest priority
   first: Cauldron checks every provider's cache and streams each torrent
   through the first one that has it cached (or, if you prefer, lists a
   stream for each provider).
2. Adjust resolutions, languages and the other filters.
3. Tap **Create addon**, then **Install in Stremio** to open the Stremio app,
   or copy the addon URL into **Add addon → Add addon via URL**.

Each addon gets its own configuration, stored encrypted in `/data/cauldron.db`
and identified by the ID in its URL. Treat a debrid addon's URL like a
password: anyone who has it can use that debrid account.

You can also create one from the command line inside the container:

```bash
docker compose exec app python scripts/make_config.py realdebrid YOUR_API_KEY
```

```bash
docker compose exec app python scripts/make_config.py p2p
```

```bash
docker compose exec app python scripts/make_config.py realdebrid KEY1 torbox KEY2
```

## Inline configuration

Other addons, such as AIOStreams, can build the addon URL themselves instead
of storing a configuration first. In place of the ID, put the configuration as
base64url-encoded JSON:

```
https://cauldron.example.com/<base64url JSON>/manifest.json
```

The JSON takes the same fields as a stored configuration. `providers` is
required and lists the debrid accounts in priority order (an empty list means
direct P2P streams):

```json
{
  "providers": [
    { "provider": "torbox", "api_key": "KEY1" },
    { "provider": "realdebrid", "api_key": "KEY2" }
  ],
  "stream_mode": "best"
}
```

Providers are `torrin`, `torbox`, `realdebrid`, `alldebrid`, `premiumize` and
`offcloud`. A stored ID is always looked up first. Such a URL carries the API
keys themselves, so treat it like a password too.

---

# REST API

## Search

Search across all enabled sources:

```bash
curl "http://localhost:8000/api/search?q=your+query"
```

---

## Availability

Check availability through a supported provider. Send the API key in the request
body so it is not included in URL logs or browser history:

```bash
curl -X POST http://localhost:8000/api/availability \
  -H "Content-Type: application/json" \
  -d '{
    "q": "your query",
    "provider": "alldebrid",
    "api_key": "YOUR_KEY"
  }'
```

The legacy GET endpoint remains available for compatibility, but is deprecated.

---

## Resolve

Resolve a magnet to a direct playback URL:

```bash
curl -X POST http://localhost:8000/api/resolve \
  -H "Content-Type: application/json" \
  -d '{
    "provider": "alldebrid",
    "api_key": "YOUR_KEY",
    "magnet": "magnet:?xt=urn:btih:..."
  }'
```

---

# API Documentation

FastAPI's interactive Swagger documentation is available at:

```text
http://localhost:8000/docs
```

OpenAPI schema:

```text
http://localhost:8000/openapi.json
```

---

# Local Development

Without Docker:

```bash
python -m venv .venv

source .venv/bin/activate

pip install -r requirements-dev.txt

cp .env.example .env

uvicorn app.main:app --reload
```

Run the same checks as CI before pushing:

```bash
ruff check .
pytest
```

`requirements.txt` holds runtime dependencies only; test and lint tools live in
`requirements-dev.txt`. Dependabot opens weekly update PRs for both, the
GitHub Actions and the Docker base image.

## Releases

The release version is defined once, in `app/__init__.py`. To release:

1. Bump `__version__` and add a `# Cauldron v<version>` section at the top of
   `RELEASE_NOTES.md` in the same PR (a test checks that the notes exist).
2. Merge the PR.

When the merge reaches `main`, the publish workflow runs the tests, creates the
`v<version>` tag and GitHub release on that merge commit with the notes from
`RELEASE_NOTES.md`, and publishes the image as `latest`, `<version>` and
`v<version>`. Don't create the release by hand: a release made before the merge
tags the previous commit.

---

# Project Layout

```text
app/
├── __init__.py          # __version__
├── main.py
├── config.py
├── models.py
├── http_client.py       # shared, pooled outbound HTTP client
├── logging_utils.py     # secret / config-ID redaction for logs
│
├── api/
│   ├── routes.py
│   ├── stremio.py       # Stremio stream + playback routes
│   ├── metadata.py      # Cinemeta lookups (IMDb fallback)
│   ├── playback_cache.py
│   └── stream_format.py # torrent -> Stremio stream objects
│
├── scrapers/
│   ├── base.py
│   ├── aggregator.py
│   ├── title_matching.py
│   ├── public_scraper.py
│   ├── public/          # one module per public source
│   │   ├── common.py
│   │   ├── bitsearch.py
│   │   ├── eztv.py
│   │   ├── nyaa.py
│   │   ├── tpb.py
│   │   ├── x1337.py
│   │   ├── yts.py
│   │   └── zilean.py
│   ├── comet.py
│   └── mediafusion.py
│
├── filtering/
│   ├── pipeline.py
│   ├── matchers.py
│   └── sorting.py
│
├── ranking/
│   ├── preferences.py
│   └── scorer.py
│
├── debrid/
│   ├── base.py
│   ├── realdebrid.py
│   ├── alldebrid.py
│   ├── premiumize.py
│   ├── torbox.py
│   ├── offcloud.py
│   ├── torrin.py
│   └── factory.py
│
└── cache/
    └── store.py
```

---

# Architecture

### `app/api/`

Contains the external API surface.

```text
routes.py
```

Provides the REST API:

```text
/api/search
/api/availability
/api/resolve
```

```text
stremio.py
```

Implements the Stremio addon protocol:

```text
/manifest.json
/stream/...
```

It is responsible for converting Cauldron results into Stremio-compatible streams and playback URLs.
Supporting modules: `metadata.py` (Cinemeta lookups), `stream_format.py`
(building stream objects) and `playback_cache.py` (short-lived playback URL
cache with per-torrent locks).

---

### `app/scrapers/`

Contains torrent sources.

```text
base.py
```

Defines the scraper interface.

```text
public_scraper.py
```

Composes the built-in public torrent sources. Each source lives in its own
module under `app/scrapers/public/` as a mixin that adds one `_search_*`
method.

```text
title_matching.py
```

Strict title / year / episode validation applied to every scraper's results.

```text
aggregator.py
```

Runs registered scrapers concurrently, applies strict result validation, deduplicates results, and hands the final set to the ranking/sorting pipeline.

---

### `app/filtering/`

Contains result filtering and sorting logic.

```text
sorting.py
```

Controls the final ordering of torrent results based on the user's selected criteria.

The sorting criteria are positional rather than weighted.

---

### `app/ranking/`

Contains ranking preferences and quality scoring.

```text
preferences.py
```

Stores user-selected ranking preferences.

```text
scorer.py
```

Provides quality/ranking calculations used by the ranking system.

---

### `app/debrid/`

Contains debrid provider implementations.

Each provider implements the common `DebridClient` interface.

---

### `app/cache/`

Contains local caching functionality.

Redis can be used as the backing store, with an in-memory fallback when Redis is unavailable.

---

# Extending Cauldron

## Add a Torrent Source

Create a scraper implementing the `Scraper` interface:

```text
app/scrapers/base.py
```

Then register it in:

```text
app/scrapers/aggregator.py
```

For a simple public site, you can instead add a mixin module under
`app/scrapers/public/` and include it in `PublicScraper`.

Make outbound requests with `app.http_client.http_session()` rather than
creating an `httpx.AsyncClient`, so connections are pooled and reused.

The scraper should return `TorrentResult` objects.

Once registered, its results automatically participate in:

* Concurrent searching
* Title filtering
* Episode validation
* Deduplication
* Cache processing
* Sorting
* Ranking

---

## Add a Debrid Provider

Implement the `DebridClient` interface:

```text
app/debrid/base.py
```

Then:

1. Create the provider implementation. If `get_playback_link`'s
   `file_index` doesn't count the files in `list_files` order, override
   `playable_files` so season-pack playback picks the right file.
2. Register it in `app/debrid/factory.py`.
3. Add the provider to the `DebridProvider` enum in `app/models.py`.
4. Add any required configuration variables to `.env.example`.
5. Add configuration generation support if required by the Stremio addon.

---

# Configuration

Cauldron is configured through environment variables.

Copy the example configuration:

```bash
cp .env.example .env
```

Important optional integrations include:

```text
BITSEARCH_ENABLED
ZILEAN_ENABLED
ZILEAN_URL
TORRIN_API_KEY
TORRIN_API_BASE
ADMIN_API_KEY
```

Set `ADMIN_API_KEY` to enable writes to shared ranking settings. Those writes
return `503` when it is not set. Send it as the `X-Admin-API-Key` header to
`POST /api/settings/ranking`; form clients can provide it as `admin_api_key`.
Generated addon configuration payloads are encrypted in SQLite. Keep the
`/data/cauldron.key` file backed up alongside `/data/cauldron.db`; existing
plaintext configurations remain readable and are encrypted when newly saved.
Refer to `.env.example` for the complete current configuration.

## Admin dashboard

Set `ADMIN_PASSWORD` to turn on a dashboard at `/admin`. It opens on a sign-in
page; once the password is entered, the browser stays signed in for 12 hours
(changing the password signs everyone out). Without `ADMIN_PASSWORD` set,
`/admin` is a 404. Serve Cauldron over HTTPS so the password isn't sent in the
clear. Ten wrong passwords from one IP lock it out for 15 minutes.

It shows:

* **Users:** saved configs, new ones in the last day and week, and how many
  configs (saved or inline) requested streams in the last day and week.
* **Traffic:** stream requests per hour over the last 24 hours, by content
  type (movie, series, anime).
* **Providers:** stream requests and playback outcomes per debrid provider:
  played, failed, fake refused, episode not in pack.
* **Sources:** each source's searches, failures, average results and
  response time, and which sites are paused after a 403 / 429.
* **Search cache:** backend and hit rate.
* **Fake torrents:** every torrent playback found to hold no video, with a
  button to unblock one.

Traffic, provider and source figures are kept in memory and start again at
each restart; config activity is stored in `/data/cauldron.db`.

## Rate limiting

Requests over a limit get `429 Too Many Requests` with a `Retry-After` header.

```text
RATE_LIMIT_PER_MINUTE=120          # per user config for addon requests, per IP for everything else
RATE_LIMIT_PER_IP_PER_MINUTE=3000  # addon requests per IP, all configs together
RATE_LIMIT_GENERATE_PER_HOUR=20    # addon configs created via the setup page, per IP
RATE_LIMIT_EXEMPT_IPS=             # comma-separated IPs/subnets never limited
```

Addon requests (`/{config}/manifest.json`, `/stream`, `/playback`) are counted
per config rather than per IP, because aggregators such as AIOStreams call
Cauldron from one server for all their users. Inline configs with no debrid
key look the same for everyone, so only the per-IP limit applies to them.
Health checks and static files are never counted. Set a limit to `0` to turn
it off. With Redis configured the counters are
shared and survive restarts; otherwise they're kept in memory.

**Behind a reverse proxy** (Nginx Proxy Manager, Caddy, Traefik…) every
request reaches Cauldron from the proxy's address. Set `FORWARDED_ALLOW_IPS` to
the proxy's address or Docker subnet so Uvicorn uses each client's real IP from
`X-Forwarded-For`:

```bash
docker network inspect npm_default --format '{{(index .IPAM.Config 0).Subnet}}'
```

```text
FORWARDED_ALLOW_IPS=172.18.0.0/16
```

If it's not set, Cauldron doesn't rate-limit requests from a proxy it doesn't
trust, and logs a warning. That keeps all users from sharing one limit.

**Behind Cloudflare** (proxied DNS, the orange cloud), Cloudflare's edge servers
sit between visitors and your proxy, and thousands of visitors share each one.
Trust Cloudflare's published ranges as well
([cloudflare.com/ips](https://www.cloudflare.com/ips/)) so each visitor gets
their own limit:

```text
FORWARDED_ALLOW_IPS=172.18.0.0/16,173.245.48.0/20,103.21.244.0/22,103.22.200.0/22,103.31.4.0/22,141.101.64.0/18,108.162.192.0/18,190.93.240.0/20,188.114.96.0/20,197.234.240.0/22,198.41.128.0/17,162.158.0.0/15,104.16.0.0/13,104.24.0.0/14,172.64.0.0/13,131.0.72.0/22,2400:cb00::/32,2606:4700::/32,2803:f800::/32,2405:b500::/32,2405:8100::/32,2a06:98c0::/29,2c0f:f248::/32
```

Uvicorn reads `X-Forwarded-For` from the right and skips trusted addresses,
so the first untrusted one is the visitor. If the access log shows real
visitor addresses rather than `172.64.x`–`172.71.x` or `104.x`, it's working.

---

# Optional Zilean Integration

Zilean can be used as an optional metadata/hash source.

When enabled, Cauldron queries Zilean using movie and series IMDb IDs.

The bundled Zilean and PostgreSQL services are intended to remain on Cauldron's private Docker network rather than being exposed directly to the host.

Enable or disable Zilean with:

```text
ZILEAN_ENABLED=true
```

or:

```text
ZILEAN_ENABLED=false
```

Zilean remains disabled by default in `.env.example`. The bundled Zilean
services only start with the Compose `full` profile and expect the Zilean
source checked out at `./zilean`.

---

# Optional Prowlarr Integration

Cauldron can search every indexer you have enabled in
[Prowlarr](https://prowlarr.com). Prowlarr does the site-specific scraping,
including sites behind Cloudflare such as **EXT (ext.to)** when you give that
indexer Prowlarr's FlareSolverr proxy (Settings → Indexers → Indexer
Proxies, matched to the indexer by tag).

Set, in `.env`:

```text
PROWLARR_URL=http://prowlarr:9696
PROWLARR_API_KEY=your_prowlarr_api_key   # Prowlarr: Settings → General
PROWLARR_INDEXER_IDS=                    # optional, e.g. 7,12; empty = all
```

`PROWLARR_URL` must be reachable from the Cauldron container: if Prowlarr runs
in another Compose stack, put both on a shared Docker network and use the
container name, or use the host's LAN address and port. Results show the
indexer they came from (e.g. `Cauldron • EXT • 1080p`) and go through the same
title validation as every other source. Torrent results only; usenet is ignored.

**Private trackers** (for example YggTorrent / YggReborn) are safe to add.
Cauldron never passes on Prowlarr's magnet links, whose tracker URLs can
contain your passkey; it builds its own from the info hash. Results from
indexers Prowlarr lists as private are only offered through debrid and play
when the debrid service already has them cached. P2P users don't get them,
since nobody can download a private torrent without the passkey. In that
indexer's Prowlarr settings, turn on **Prefer Magnet URL** so Cauldron gets
the info hash.

Some indexers (LimeTorrents, for example) don't include the info hash in
search results, so Prowlarr has to open each release's page to get the magnet,
a couple of seconds apart. Cauldron keeps whatever resolves within its time
limit and skips the rest, but those indexers add little and slow Prowlarr
down: leave them out of `PROWLARR_INDEXER_IDS` if you see
`download-link lookups cut off` in the logs.

Cauldron asks each enabled torrent indexer separately, so one slow indexer
only loses its own results instead of making the whole Prowlarr search time
out. An indexer that misses `PROWLARR_TIMEOUT_SECONDS`, or fails, twice in
a row is skipped for 5 minutes, and the log names it: `Prowlarr indexer(s)
didn't answer ... : Name` for slow ones, `Prowlarr indexer(s) failed for ...:
Name (HTTP 400: Prowlarr's reason)` for broken or blocked ones. Fix or disable
it in Prowlarr if it keeps showing up.

---

# Optional Bitsearch Integration

Bitsearch can be enabled or disabled independently:

```text
BITSEARCH_ENABLED=true
```

Bitsearch uses a small local cache to reduce repeated requests and respect its request allowance.

---

# Sources Searched

Cauldron can aggregate results from the following sources:

* **The Pirate Bay** — public torrent search.
* **1337x** — public torrent search.
* **YTS** — movie-focused API search.
* **Nyaa** — anime-focused public search; searched with the episode number
  for Kitsu (anime catalog) requests.
* **EZTV** — series-focused API search.
* **Bitsearch** — API-backed search with local request caching.
* **Knaben** — API search across many public trackers at once.
* **UIndex** — general public torrent index.
* **IlCorsaroNero** — Italian torrent index. Searched only for users whose
  language settings (languages, required or preferred languages) include
  Italian. For them Cauldron also looks up the Italian title on Wikidata
  (no key needed) and searches Knaben and UIndex by it as well, so releases
  named in Italian ("Il.Signore.degli.Anelli...") are found.
* **Torrin** — Torrin aggregation/search integration.
* **Comet** and **MediaFusion** — Stremio addons queried by IMDb ID. They
  default to the public forthewizards.uk instances; set `COMET_URL` /
  `MEDIAFUSION_URL` to use your own, or to an empty value to turn one off.
* **Zilean** *(optional)* — self-hosted hash-list metadata source.
* **Prowlarr** *(optional)* — every indexer enabled in your own Prowlarr,
  e.g. **EXT (ext.to)** and other Cloudflare-protected sites via Prowlarr's
  FlareSolverr proxy. See [Optional Prowlarr Integration](#optional-prowlarr-integration).

Not every source is enabled in every deployment.

Each public site can be turned off:

```text
TPB_ENABLED=true
X1337_ENABLED=true
NYAA_ENABLED=true
YTS_ENABLED=true
EZTV_ENABLED=true
BITSEARCH_ENABLED=true
KNABEN_ENABLED=true
UINDEX_ENABLED=true
ILCORSARONERO_ENABLED=true
```

A site that answers **403** (usually Cloudflare blocking your server) is
skipped for 15 minutes, and one that answers **429** (rate limited) for as
long as it asks in `Retry-After` (5 minutes if it doesn't say, at most 15).
Each site also has its own time limit, so one slow site no longer costs the
results of all the others. Nyaa, an anime site that rate-limits quickly, gets
one query per search.

Regardless of source, returned results pass through Cauldron's validation pipeline before being presented to Stremio.

---

# Result Processing Pipeline

For a typical Stremio request, Cauldron processes results in this order:

```text
1. Receive Stremio request
             │
             ▼
2. Determine movie / series / episode
             │
             ▼
3. Query registered scrapers concurrently
             │
             ▼
4. Collect raw TorrentResult objects
             │
             ▼
5. Validate title
             │
             ▼
6. Validate season / episode
             │
             ▼
7. Deduplicate by info hash
             │
             ▼
8. Determine cache status where available
             │
             ▼
9. Apply user's sorting priorities
             │
             ▼
10. Generate Stremio stream entries
             │
             ▼
11. Resolve selected torrent through debrid
             │
             ▼
12. Return direct playback URL
```

This separation keeps source searching, validation, cache checking, ranking, and playback resolution independent.

---

# Privacy & Security

People reasonably ask whether a debrid addon is safe to give their API keys to.
Here is exactly what Cauldron does with them:

* **Open source.** Everything the server does is in this repository (MIT
  licence), and the published Docker images are built from it by GitHub
  Actions after tests and linting pass.
* **Encrypted at rest.** Each addon's settings, including its API keys, are
  encrypted (Fernet) in `/data/cauldron.db`. The key lives in
  `/data/cauldron.key` on the same server.
* **Kept out of logs.** API keys and addon IDs are masked in the application
  and access logs, including in the URLs of requests to debrid providers.
* **Never shown back.** The setup page never pre-fills or re-displays a key.
* **Your addon URL is a password.** Anyone with a debrid addon's URL can use
  those debrid accounts through that server, so don't share it.

What it can't protect against: whoever runs a Cauldron server holds the
encryption key, so the operator of a **public instance** could read the keys
saved on it. For full control, self-host (see Quick Start); it takes one
`docker compose up -d`. With **P2P** (no debrid service) no keys are stored.

---

# Support

Cauldron is free and open source. If it's useful to you, you can support its
development on [Ko-fi](https://ko-fi.com/wizaardd). Bug reports, feedback and
pull requests are just as welcome.

---

# Legal Note

Cauldron is infrastructure software.

It searches publicly available torrent indexes and interfaces with debrid services using accounts and API credentials supplied by the user.

No media content is hosted by Cauldron itself.

The user is responsible for ensuring that their use of Cauldron, the sources it accesses, and any content they retrieve complies with applicable laws and the terms of the services they use.
