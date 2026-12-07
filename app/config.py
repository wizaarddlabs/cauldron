"""
Application configuration.
All values are overridable via environment variables / .env file.
"""
import json
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app import __version__


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # --- General ---
    app_name: str = "Cauldron"
    log_level: str = "INFO"
    addon_id: str = "community.cauldron"
    addon_name: str = "Cauldron"
    addon_version: str = __version__
    addon_url: str = "http://localhost:8000"
    admin_api_key: str | None = Field(
        default=None,
        description="Required to change shared ranking preferences",
    )
    admin_password: str | None = Field(
        default=None,
        description="Password for the /admin dashboard; unset turns it off",
    )
    kitsu_api_base: str = "https://kitsu.app/api/edge"

    # --- Debrid provider API bases (rarely need changing) ---
    realdebrid_api_base: str = "https://api.real-debrid.com/rest/1.0"
    alldebrid_api_base: str = "https://api.alldebrid.com/v4.1"
    premiumize_api_base: str = "https://www.premiumize.me/api"
    torbox_api_base: str = "https://api.torbox.app/v1/api"
    torrin_api_base: str = "https://api.torrin.app"
    torrin_api_key: str | None = None
    offcloud_api_base: str = "https://offcloud.com/api"
    offcloud_fetch_sizes: bool = True  # Fetch file sizes via HEAD requests (adds latency)
    offcloud_size_cache_ttl: int = 60 * 60  # 1 hour cache for file sizes
    # --- Cache ---
    redis_url: str | None = Field(default=None, description="e.g. redis://localhost:6379/0")
    cache_ttl_search: int = 60 * 60       # 1 hour for scrape results (increased for high-traffic)
    cache_ttl_availability: int = 60 * 15  # 15 min for debrid-cache checks
    # Stremio searches: complete result sets per title/episode, so repeat
    # requests (and other users) don't wait for every source again.
    cache_ttl_stream_search: int = 60 * 30
    # Searches that found nothing: short, so a newly released episode or
    # film shows up soon after its first release appears.
    cache_ttl_stream_search_empty: int = 60 * 5
    redis_max_memory: str = "512mb"      # Redis max memory limit for production
    redis_eviction_policy: str = "allkeys-lru"  # Evict least recently used keys
    disable_cache: bool = False  # Allow running without Redis for minimal setup

    # --- Search behavior ---
    max_results_per_scraper: int = 200  # Soft limit for individual scrapers (can be exceeded)
    scrape_timeout_seconds: int = 20
    # Stremio searches reply after this many seconds once any source has
    # answered; slower sources finish in the background and fill the cache.
    search_soft_timeout_seconds: float = 4.5
    httpx_max_connections: int = 100  # Max concurrent connections in the shared HTTP pool
    httpx_max_keepalive_connections: int = 20  # Idle connections kept open for reuse
    bitsearch_enabled: bool = True
    # bitsearch.to redirects every request to bitsearch.eu.
    bitsearch_api_base: str = "https://bitsearch.eu/api/v1"
    # Public torrent sites (each can be turned off). A site that answers
    # 403 / 429 is also paused automatically for a few minutes.
    tpb_enabled: bool = True
    x1337_enabled: bool = True
    nyaa_enabled: bool = True
    yts_enabled: bool = True
    eztv_enabled: bool = True
    # Meta-index of many public trackers, and a general public index.
    knaben_enabled: bool = True
    uindex_enabled: bool = True
    # Italian index, searched only for users whose language settings
    # include Italian (with the Italian title looked up on Wikidata).
    ilcorsaronero_enabled: bool = True
    bitsearch_api_key: str | None = None
    bitsearch_cache_ttl_seconds: int = 60 * 60
    # Zilean is a self-hosted, optional index of DMM hash-list metadata.
    zilean_enabled: bool = False
    zilean_url: str = "http://zilean:8181"
    zilean_max_results: int = 100
    # Comet / MediaFusion Stremio addons queried by IMDb ID. Set to another
    # instance (e.g. http://comet:8001 on a shared Docker network), or to an
    # empty value to stop using that source. A full addon URL with a config
    # path, or one ending in /manifest.json, also works.
    comet_url: str = "https://comet.forthewizards.uk"
    mediafusion_url: str = "https://mediafusion.forthewizards.uk"
    # Rate limits (0 turns one off); see app/rate_limit.py. Behind a reverse
    # proxy, set FORWARDED_ALLOW_IPS (read by Uvicorn) to the proxy's address
    # or subnet so the real client IP is used.
    rate_limit_per_minute: int = 120          # per user config (addon requests) / per IP (other pages)
    rate_limit_per_ip_per_minute: int = 3000  # addon requests per IP, all configs together
    rate_limit_generate_per_hour: int = 20
    # Comma-separated IPs or CIDR subnets never rate limited, e.g. a busy
    # AIOStreams instance.
    rate_limit_exempt_ips: str = ""

    # Prowlarr (optional): searches every indexer enabled there, e.g. EXT /
    # ext.to via Prowlarr's FlareSolverr proxy. Disabled unless URL and key
    # are both set.
    prowlarr_url: str | None = None
    prowlarr_api_key: str | None = None
    # Comma-separated Prowlarr indexer IDs to search; empty searches all.
    prowlarr_indexer_ids: str = ""
    prowlarr_timeout_seconds: int = 15

    # --- CORS ---
    # Read as a plain string: pydantic-settings JSON-decodes list-typed env
    # vars, so CORS_ORIGINS=* (or a,b) would crash at startup. Accepts "*",
    # a comma-separated list, or a JSON list.
    cors_origins_raw: str = Field(
        default="*",
        validation_alias="CORS_ORIGINS",
        description="Allowed CORS origins",
    )

    @staticmethod
    def addon_base_url(url: str | None) -> str:
        """Normalise a Stremio addon URL to the base that /stream/... is added to."""
        base = (url or "").strip().rstrip("/")
        if base.endswith("/manifest.json"):
            base = base[: -len("/manifest.json")]
        return base.rstrip("/")

    @property
    def cors_origins(self) -> list[str]:
        raw = self.cors_origins_raw.strip()

        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
            except ValueError:
                parsed = None

            if isinstance(parsed, list):
                return [str(origin).strip() for origin in parsed if str(origin).strip()]

        origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
        return origins or ["*"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
