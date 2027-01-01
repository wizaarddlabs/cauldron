# Cauldron v1.2.12

## Fixes
- Trailers are no longer offered as the film. Releases named as a trailer or teaser (including "трейлер", "tráiler" and "bande-annonce") are hidden unless the title asked for contains that word.
- Fake WEB-DLs of films still in cinemas are hidden. For 30 days after a film's release date, releases claiming a home-video source (WEB-DL, WEB, WEBRip, BluRay, BDRip, DVDRip, HDRip) are hidden when cam, telesync or telecine copies exist for it, which shows the film opened in cinemas. Films released straight to streaming have no cams, so their WEB-DLs stay. The release date comes from Cinemeta; without one nothing is hidden.

# Cauldron v1.2.11

## Improvements
- EZTV now finds older episodes of long-running shows. EZTV lists a show's torrents newest first, 100 at a time, so older seasons were out of reach. Cauldron now keeps fetching pages until it reaches releases older than the requested episode, up to 5 pages (about 500 releases). Recent episodes still take a single request.

# Cauldron v1.2.10

## Fixes
- EZTV now searches for the requested show. It was sent the IMDb ID with its "tt" prefix, which EZTV's API doesn't accept, so it returned its 50 newest uploads for every show and real episodes were missed. The ID is now sent as a number.
- EZTV results are kept only when their IMDb ID matches the requested show, so unrelated torrents can't get through the looser matching given to sources that search by IMDb ID.
- Removed the EZTV fallback that scanned the newest uploads by title, which almost never found anything.

# Cauldron v1.2.9

## Dependencies
- rapidfuzz 3.14.7 → 4.0.1 (major version; used for fuzzy title matching, behaviour unchanged in tests)
- fastapi 0.168.1 → 0.168.4
- python-multipart 0.0.34 → 0.0.37
- Dev only: ruff 0.17.8, httpx2 2.18.2

No functional changes.

# Cauldron v1.2.8

## New
- **linux/arm64 images.** `ghcr.io/wizaarddlabs/cauldron` is now published for linux/arm64 as well as linux/amd64, so it runs on a Raspberry Pi 4/5, Apple Silicon hosts and ARM cloud servers. Docker picks the right image automatically, so you don't need to change the tag.

## Build
- Pull requests also build and start the arm64 image, so an arm64-only failure shows up before release.

# Cauldron v1.2.7

## Fixes
- Shows requested as "anime" with an IMDb ID now get the right episode. Some catalogs and AIOStreams send regular shows that way, for example `anime/tt0452046:2:8` for Criminal Minds S2E8. Cauldron dropped the season and episode for these requests and returned every episode of the show (165 streams for that request). They're now handled as series. Requests with Kitsu IDs (`kitsu:...`) still use the anime path.

# Cauldron v1.2.6

## Fixes
- Shows released under their owner's name now find streams. "Tyler Perrys Sistas S10E22" is accepted for Sistas, and "Marvels Daredevil S01E01" for Daredevil. This applies only to sources that search by IMDb ID (EZTV, Comet, MediaFusion, Zilean), only to a prefix of one to three words ending in a possessive, and the season and episode must still match.

## Dependencies
- fastapi 0.166.0, uvicorn 0.56.0, pydantic-settings 2.16.4, cryptography 51.0.1.

# Cauldron v1.2.5

## Fixes
- **Russian-tracker releases match.** Releases from Russian trackers (RuTracker style) list several titles separated by ` / ` with the English one in the middle, and write the season and episodes in Russian: `Название / Title / Сезон: 1 / Серии: 1-30 из 30 [2021 WEB-DL 1080p]`. Cauldron used to reject them because it expects the title first and only understands `S01`, `Season 1` and similar. Now:
  - Each ` / `-separated title in the name is checked, for series and movies.
  - `Сезон: N` is read as the season, and `Серии: A-B` as the episodes the pack covers. A partial pack (`Серии: 1-10 из 30`) is only offered for episodes 1-10, and `Серии: 5 из 30` counts as a single episode, not a pack.
  - Full-season packs are still only shown when **Allow season packs** is on.
- **Invalid Real-Debrid key notice.** If Real-Debrid rejects your API key (invalid, expired, or an account without premium), the stream list now starts with a notice telling you to add a current key on the setup page, as TorBox already does.

# Cauldron v1.2.4

## Fixes
- **Failing Prowlarr indexers are named, with Prowlarr's reason, and skipped.** When Prowlarr searches a single indexer and that indexer fails (blocked by Cloudflare, broken, rate-limited), it answers `400 Bad Request`. Cauldron used to log a bare "400 Bad Request" line for every indexer and query, six lines per series search. It now logs one line per search that names each failing indexer and gives Prowlarr's own error message, for example `Prowlarr indexer(s) failed for 'Elsbeth': Uindex (HTTP 400: ...)`. An indexer that fails twice in a row is skipped for 5 minutes, just like a slow one, so dead indexers stop being asked on every search.

# Cauldron v1.2.3

## Fixes
- **One slow Prowlarr indexer no longer sinks the whole search.** Prowlarr waits for its slowest indexer before answering, so a single hanging indexer made every search time out and threw away the results of the fast ones. Cauldron now asks each enabled torrent indexer separately and keeps whatever answers in time. An indexer that misses the timeout twice in a row is skipped for 5 minutes, and the log names it (`Prowlarr indexer(s) didn't answer ...: Name`) so you know which one to disable. `PROWLARR_INDEXER_IDS` still limits which indexers are asked. If Prowlarr's indexer list can't be read, Cauldron falls back to one combined search.
- **Brand-new shows get streams.** When Cinemeta doesn't have a title yet (shows added to IMDb in the last few days), or doesn't answer at all, Cauldron now takes the name and year from IMDb's own title search. The result is cached for 6 hours.
- Cinemeta lookups give up after 10 seconds instead of 15, so a slow Cinemeta holds up a stream request for less time.

# Cauldron v1.2.2

## Fixes
- **Title details are cached.** Cauldron now remembers what Cinemeta says about a film or series for 6 hours, so repeated stream requests for the same title no longer look it up every time.
- **A slow Cinemeta no longer causes an error.** If Cinemeta times out or is unreachable, Cauldron logs one line and returns no streams instead of an error and a long traceback. Try again a moment later.
- **Censored titles match.** Titles such as *Don't F\*\*k with Cats* now match releases however the word is written (`Fuck`, `F*ck`, `F**k`, `Fk`).
- **Series releases without the subtitle.** For series titled *Name: Subtitle*, releases named only *Name* are accepted from sources that search by IMDb ID (Comet, MediaFusion, Zilean, EZTV). The main name must be at least two words, so *Dexter* releases still don't match *Dexter: Resurrection*.

## New
- **Invalid TorBox key notice.** If TorBox rejects your API key because it is invalid or has expired, the stream list now starts with a notice telling you to add a current key on the setup page.

# Cauldron v1.2.1

## Fixed

- **Sites that are down are paused, not waited on.** A public site that
  times out, can't be reached, or answers with a Cloudflare 52x error
  ("origin unreachable", e.g. IlCorsaroNero's 522) twice in a row is now
  skipped for 5 minutes, like sites that refuse requests. Searches no longer
  spend seconds on a site that is down every time.
- **Movie links with an episode number no longer fail.** Some clients ask for
  a movie as "tt0087056:1:1"; Cauldron passed that whole ID to Cinemeta and
  answered with an error. The film is now looked up by its IMDb ID.

## Tip

- UIndex is behind Cloudflare's bot check on many servers (Cauldron pauses it
  after the first 403). If you run Prowlarr with FlareSolverr, add Prowlarr's
  built-in **Uindex** indexer with your FlareSolverr tag and set
  `UINDEX_ENABLED=false`.

# Cauldron v1.2.0

## New

- **Two new sources for everyone: Knaben and UIndex.** Knaben searches many
  public trackers at once, so it finds releases the other sites miss, in
  every language. UIndex is a large general public index. Both can be turned
  off with `KNABEN_ENABLED=false` / `UINDEX_ENABLED=false`.
- **More Italian content.** For users whose language settings (languages,
  required or preferred languages) include Italian, Cauldron now also:
  - searches **IlCorsaroNero**, the main Italian torrent index;
  - looks up the film or series' Italian title on Wikidata (no key needed)
    and searches Knaben and UIndex by it too, so releases named in Italian
    ("Il.Signore.degli.Anelli...") are found and matched.

  These results are added to the usual ones and cached separately, so other
  users' searches are unchanged. Turn IlCorsaroNero off with
  `ILCORSARONERO_ENABLED=false`.

## Improved

- Torrent sizes written with a decimal comma ("1,4 GB") or binary units
  ("2.1 GiB") are now read correctly.

# Cauldron v1.1.8

## Fixed

- **P2P streams now load.** Cauldron listed a torrent's magnet link as its
  peer source, a format Stremio doesn't accept. Stremio only uses the
  sources a stream lists, so the torrent never found any peers and stayed on
  "loading". P2P streams now list the torrent's DHT and trackers in Stremio's
  own format, plus a few well-known public trackers so torrents without any
  trackers still connect quickly.

# Cauldron v1.1.7

## Fixed

- **P2P streams play the right episode too.** Comet and MediaFusion say
  which file in a torrent each stream is for. Cauldron now passes that on to
  Stremio, so a complete-series pack listed as "Fringe.S02E20.1080p.mkv"
  plays S02E20 instead of the largest file (the pilot). Without debrid,
  season packs from these sources now show up too, since the file to play is
  known.

# Cauldron v1.1.6

## Fixed

- **Episodes from Comet no longer play the wrong file.** Comet lists the
  files inside a pack by file name, so a complete-series pack can show up as
  "Fringe.S02E20.1080p.mkv". Cauldron treated it as a single episode and
  played the largest file, usually the pilot. Every series stream now tells
  playback which episode to play, and playback picks that episode's file
  from whatever the torrent holds.
- A single-episode torrent whose video isn't named after the episode
  ("video.mkv") still plays. One whose only video is a different episode is
  refused instead of played.

# Cauldron v1.1.5

## Fixed

- **TorBox season packs no longer play the wrong episode.** If TorBox
  refused the link for the chosen episode's file, Cauldron used to ask for
  the whole torrent instead, and TorBox answered with the pack's first file
  (often S01E01). Now a failed file request is retried, and playback reports
  the error if it keeps failing. The same applies to choosing one film out
  of a collection.
- **Videos inside a Subs or Subtitles folder are never played.** Some fake
  releases hide a "Video.mkv" in a Subs folder. If that is the torrent's
  only video, it is now refused as having no video file.

# Cauldron v1.1.4

## Added

- **Discord community.** Join at https://discord.gg/4VCWA3GnE for help and
  release announcements. The link is in the README and in the footer of the
  settings page.

# Cauldron v1.1.3

## Changed

- **Faster Offcloud playback.** Starting a stream on Offcloud no longer looks
  up the size of every file in the torrent, only of files that may be the
  video: .nfo, .txt and image files are skipped.
- Dependencies updated: cryptography 51.0.0 and rapidfuzz 3.14.7.

# Cauldron v1.1.2

## Fixed

- **Uncached torrents no longer hang playback for 30 seconds.** Playing a
  torrent that TorBox or Real-Debrid is still downloading used to wait the
  full 30 seconds and fail with a cryptic error (`'NoneType' object is not
  iterable` on TorBox). Cauldron now checks after a few seconds and answers
  "Not cached on torbox yet: downloading (37%)". Cached torrents play as
  before. The admin dashboard counts these as "Still downloading".
- File lists a provider reports as empty (`null`) are handled on TorBox,
  AllDebrid, Offcloud and Torrin.

# Cauldron v1.1.1

## Changed

- **The admin dashboard has a sign-in page.** `/admin` now asks for
  `ADMIN_PASSWORD` on its own page instead of the browser's user name and
  password popup. Signing in lasts 12 hours, with a Sign out button on the
  dashboard; changing `ADMIN_PASSWORD` signs everyone out.

# Cauldron v1.1.0

## New

- **Anime catalogs work.** Stremio anime catalogs such as Anime Kitsu name
  shows by Kitsu ID (`kitsu:46474:5`), which Cauldron didn't accept, so
  anyone browsing anime that way saw no Cauldron streams. Cauldron now looks
  Kitsu IDs up on Kitsu's API and searches for the episode under every title
  Kitsu lists (English, romaji, abbreviations), with anime-style queries
  (`Sousou no Frieren 05`) on Nyaa, the public sites and Prowlarr, and the
  Kitsu ID on Comet.
  - Releases match however anime groups name them:
    `[SubsPlease] Sousou no Frieren - 05 (1080p)`, `Frieren S01E05`,
    `[Erai-raws] Shingeki no Kyojin Season 2 - 05`.
  - Kitsu lists each season as its own show. For a "Season 2" entry, only
    releases naming season 2 match, so a first-season `- 05` isn't offered.
  - Season packs and batches play the requested episode's file, including
    files named `Show - 05.mkv`.
- **Admin dashboard at `/admin`.** Set `ADMIN_PASSWORD` to turn it on; the
  browser asks for the password. It shows saved and active configs, stream
  requests per hour and by content type, playback outcomes per debrid
  provider, each source's health and speed, search-cache hit rate, and the
  fake-torrent list with an unblock button. Without `ADMIN_PASSWORD`,
  `/admin` doesn't exist. Ten wrong passwords lock an IP out for 15 minutes.

## Fixed

- The addon manifest declared an ID prefix (`k2`) that nothing handled. It
  now declares `kitsu`, and the `anime` content type.

# Cauldron v1.0.3

## Improved

- **Fake torrents are hidden once found.** v1.0.2 refuses to play a torrent
  with no video file (a fake "WEB-DL" that is really an `.exe`), but it still
  appeared in everyone's results, often marked cached. Cauldron now
  remembers each torrent it refuses, in the `fake_torrents` table of
  `/data/cauldron.db`, and leaves it out of all results from then on, across
  restarts. The log shows `Hid N known fake torrent(s)` when it does. Only
  torrents whose file list Cauldron has read and found to hold no video are
  recorded, never on the strength of a name.

# Cauldron v1.0.2

## Fixed

- **The wrong episode played from multi-episode releases.** Releases named
  with an episode range, such as `Show.S02E01-E10`, were taken for a single
  episode: they were offered for the first and last episodes of the range
  only, and playback ran the largest file in the torrent, usually another
  episode. Ranges (`S02E01-E10`, `S02E01-10`, `S01E01 to E09`) and
  multi-episode names (`S01E08E09`) now match every episode they cover, and
  playback picks the requested episode's file, as for season packs. P2P skips
  them, as it skips packs, since Stremio would play an arbitrary file.
- **Fake releases with no video were played.** When none of a torrent's files
  looked like a video, playback fell back to the provider's first file, so a
  fake release carrying only an `.exe` was handed to the player. Playback now
  refuses torrents whose files all have non-video extensions, and logs
  `Refusing playback`. A video next to such a file still plays.

# Cauldron v1.0.1

## New

- **Sort by language.** Sorting has a new **Language** option that puts
  releases in your preferred languages first. Move it anywhere in the
  priority list like the other options: for example Cache Status, Language,
  Resolution shows cached streams first, with your languages first among
  them. With no preferred languages chosen, it changes nothing.

## Fixed

- **Preferred languages did nothing in Stremio.** The setting was only read
  by the REST API's ranking, never when sorting Stremio streams. Addons
  already saved with preferred languages now use them straight after cache
  status (or first, if cache status isn't in their sort order), with no need
  to reinstall. Addons without preferred languages sort exactly as before.

## Changed

- The settings page now says that **Quality preferences** and **Seeder
  weight** don't change Stremio streams yet. Stremio streams follow the
  Sorting order.

# Cauldron v1.0.0

Cauldron is now 1.0. It has run a public instance with thousands of saved
configs, and every supported debrid service has been confirmed working in
production. From this release on, **saved addon URLs and inline configs stay
compatible**: an addon installed today keeps working after future updates
without being reinstalled.

## What Cauldron does

- **Searches many sources at once.** The Pirate Bay, 1337x, YTS, Nyaa, EZTV
  and Bitsearch, plus Zilean, Prowlarr, Comet and MediaFusion if you run
  them. Each source runs on its own, so one slow or failing source never holds
  up the rest, and sites that rate-limit or block Cauldron are paused for a
  while instead of being hit on every search.
- **Fast replies to Stremio.** Cauldron answers as soon as it has usable
  results, usually within about 4.5 seconds. Slower sources finish in the
  background, and the full result set is cached for 30 minutes for whoever
  asks next.
- **Strict matching.** A search for *Cars* doesn't return *Cars 2* or
  *Counting Cars*, and *Blade Runner* (1982) doesn't return *Blade Runner
  2049*. Episodes are matched in every common format (`S01E01`, `1x01`, ...),
  and requests for episode numbers far past the end of a show get no streams
  straight away, without a search.
- **Season packs.** With **Allow season packs** on, whole-season torrents are
  listed for an episode, and playback picks that episode's file from inside
  the pack. Each pack has its own binge group, so Stremio's "next episode"
  stays in the same pack.
- **Debrid providers:** Real-Debrid, AllDebrid, Premiumize, TorBox, Torrin and
  Offcloud, or P2P with no debrid at all. One addon can check several
  providers at once. Cache status is checked live, and a provider that can't
  tell shows **❔ Unknown** rather than "uncached".
- **Your filters, your order.** Cached only, minimum seeders, maximum size,
  excluded languages and a limit per resolution; sort by any order of cached,
  resolution, seeders, quality, size and leechers.
- **Playback that doesn't waste your account.** Torrents already in your
  debrid account are reused rather than added again, and playback links are
  cached for 5 minutes so the player's repeated requests don't hit your
  provider each time.
- **REST API:** `/api/search`, `/api/availability` and `/api/resolve` for
  your own apps and scripts.

## Security and privacy

- Saved configs are encrypted at rest. Logs show only a short prefix of each
  config ID and never show API keys.
- Magnets from private trackers are rebuilt from the info hash, so tracker
  passkeys never leak, and private-indexer results are offered only through
  debrid.
- Per-IP rate limits protect the server and the sites it searches.

## Self-hosting

- One `docker compose` file runs Cauldron and Redis. The `full` profile adds
  Zilean with its Postgres database.
- Images are published automatically for every release.

## Since v0.9.24

- No code changes. This release marks the v0.9 series stable.

# Cauldron v0.9.24

## Fixed

- **Torrin playback still never started.** Torrin lists a torrent's files
  without marking any of them as selected, even after all files are chosen.
  Cauldron only kept files marked selected, so it saw an empty list and
  waited until playback timed out. When no file is marked, every listed file
  is now playable.

# Cauldron v0.9.23

## Fixed

- **Real episodes hidden as "no such episode".** v0.9.22 skipped searches for
  episodes past the end of what Cinemeta lists, including whole seasons it
  doesn't list. Catalogs built from TMDB or TVDB number seasons differently,
  so real episodes such as S13E4 of a show Cinemeta splits into fewer
  seasons got no streams. Season numbers are no longer compared: a search is
  skipped only for an episode number far beyond any season of the show (more
  than twice its longest season, and at least ten episodes past it), which
  still stops clients stepping through S3E229, S3E230, ...
- **Torrin playback never started.** After adding a torrent, Cauldron waited
  for Torrin to list its files, which never happened within the 30 seconds
  allowed. Like Real-Debrid, whose API Torrin follows, Cauldron now selects
  all files right after adding the torrent. While waiting, the log shows
  Torrin's own status and progress for the torrent.

# Cauldron v0.9.22

## Fixed

- **Torrin showed nothing as cached.** Cauldron checked Torrin through its
  Real-Debrid-compatible availability endpoint, which now answers with an
  empty object for every torrent. That read as "not cached", so anyone using
  Torrin with "cached only" switched on got no streams at all. Cauldron now
  uses Torrin's own batch check, `POST /api/availability`. An answer that says
  nothing about a torrent leaves it marked unknown instead of uncached, and
  torrents already downloaded in the user's Torrin account always show as
  cached.

## Improved

- **No searches for episodes that don't exist.** Some clients step through
  episode numbers far past the end of a season (S3E229, S3E230, ...), and each
  request ran a full search against every source, including slow live
  scrapers and Prowlarr. Cauldron now checks the episode against Cinemeta's
  episode list and answers with no streams straight away when it is well past
  the last listed episode. A margin of a few episodes, and the next season
  not yet being listed, still search normally, so a brand-new episode is
  never blocked while Cinemeta catches up.

# Cauldron v0.9.21

## Fixed

- **Zilean's database never vacuumed.** In the `full` profile, the Postgres
  container that holds Zilean's torrent index ran with Docker's default 64MB
  of shared memory. Once the `Torrents` table grows to around a million rows,
  Postgres runs VACUUM with parallel workers that need more than that, so every
  run failed with `could not resize shared memory segment ... No space left on
  device`, leaving dead rows and stale planner statistics to pile up. The
  service now sets `shm_size: 256mb`. Existing installs pick it up with
  `docker compose --profile full up -d zilean-postgres`; the data is kept.

# Cauldron v0.9.20

## Fixed

- **Empty stream lists when a better answer was a second away.** To reply
  quickly, a search answers once the fast sources hold any results for the
  title, even if slower ones are still running. Season packs counted, so for
  someone with season packs turned off the reply could hold only packs, which
  were then dropped, leaving no streams while Prowlarr returned the episode
  moments later. The early reply now waits until at least one result passes
  the same episode filter the stream list will apply.

# Cauldron v0.9.19

## Improved

- **Identical searches share one lookup.** When the same title was requested
  twice at once (a page reopened, or two people opening it), each request
  queried every source separately, doubling the load on slow indexers such as
  Prowlarr and on rate-limited public sites. A request now joins an identical
  search that is already running and uses its results.

# Cauldron v0.9.18

## Fixed

- **Movie collections played the wrong film.** Picking "The Matrix" from a
  trilogy pack played *The Matrix Reloaded*, the pack's largest file.
  Collections (trilogies, box sets, packs naming several years) now play the
  file carrying the requested film's year, and fall back to the largest video
  when no file name has a year.

# Cauldron v0.9.17

## Improved

- **The Pirate Bay backs off properly.** apibay limits each server IP, not
  each search, so with many people searching at once TPB was refused again
  the moment its 5-minute pause ended. TPB now gets at most one request every
  5 seconds across all searches; searches in between skip it. A source that
  is refused again right after its pause now waits twice as long each time,
  up to an hour, and goes back to normal once it answers.

## Fixed

- **Specials (Season 0) found nothing.** Season 0 was treated as "no
  season", so Prowlarr, the public sites and Zilean were searched without
  `S00E01` and every result was filtered out. Specials are now searched like
  any other episode.

# Cauldron v0.9.16

## Improved

- **The Pirate Bay is paused far less often.** Each search sent apibay up to
  three queries in a row, and apibay answers the second with "too many
  requests", which paused TPB for 5 minutes for everyone. TPB now gets one
  query per search: the episode (`Show S06E10`) for series, the title for
  movies. Season packs are still found through the other sources.

# Cauldron v0.9.15

## Fixed

- **Movies could still play a non-video file on TorBox.** TorBox briefly
  answers "not found" for a torrent it has just added. v0.9.14 then fell back
  to the first file listed, which can be a `.md5` or `.nfo`. Playback now
  waits and retries until the files are listed, then plays the largest video.
- **Titles Cinemeta doesn't know yet returned an error.** New or obscure
  titles with no name in Cinemeta made stream requests fail with a 404. They
  now return an empty list.

# Cauldron v0.9.14

## Fixed

- **Some movies played a text file instead of the film.** For movies and
  single-episode torrents, playback used the first file the debrid service
  listed, which in many releases is a `.txt`, `.nfo` or image (for example
  `PSArips.com.txt`), so the stream failed to play. Playback now picks the
  largest video file, skipping samples and extras, on every provider. Season
  packs already picked the right episode file and are unchanged.

# Cauldron v0.9.13

## Improved

- **AIOStreams users no longer share one rate limit.** AIOStreams calls
  Cauldron from its own server for all of its users, so they all counted
  against a single 120-per-minute limit for that server's IP and a busy
  instance would start getting errors. Addon requests are now limited per
  user config (120 per minute), with a much higher per-IP ceiling
  (`RATE_LIMIT_PER_IP_PER_MINUTE`, default 3000) as a backstop. Setup pages
  are still limited per IP as before.
- **`RATE_LIMIT_EXEMPT_IPS`** lists IPs or subnets that are never limited,
  for example an AIOStreams instance you trust.

## Fixed

- **Deleted or mistyped configs showed nothing.** Stream requests for a
  config that doesn't exist returned a 404, which Stremio and AIOStreams show
  as an empty list. They now return one stream saying the config no longer
  exists, linking to the setup page.

# Cauldron v0.9.12

## Improved

- **New episodes show up sooner.** A search that found nothing was cached for
  30 minutes, like any other, so an episode that had just aired kept showing
  no results for half an hour even after releases appeared. Empty searches are
  now cached for 5 minutes (`CACHE_TTL_STREAM_SEARCH_EMPTY`); searches with
  results are still cached for 30.

# Cauldron v0.9.11

## Fixed

- **Anime episodes were never found.** Anime releases number episodes
  without a season (`[Group] Show - 11 [1080p]`, `Show Episode 11`), so the
  episode filter dropped every one. For season 1, these absolute episode
  numbers now match, unless the name says it's a different season.
- **The episode filter kept the wrong episodes.** It matched text anywhere in
  the name, so episode 1 also matched S01E10-S01E19, and 1x01 matched 11x01.
  Episode and season numbers now have to match exactly.
- **Requiring English dropped most English releases.** English releases
  rarely say "English" in the name, so with English under Required languages
  only tagged ones were kept, often none. Requiring English now also keeps
  releases with no language tag. Tagged foreign releases are still dropped.

# Cauldron v0.9.10

## Fixed

- **The default filters hid results.** The setup page offers nine
  resolutions (2160p down to 240p, plus Unknown), but the filter only knew
  2160p, 1080p and 720p. Releases tagged 480p, 576p or 1440p, SD releases
  (DVDRip, SDTV, XviD) and releases with no resolution in the name were all
  dropped, even with every box ticked. Older shows often returned nothing.
  Every offered resolution is now recognised, SD sources count as 480p, and
  Unknown keeps names without a resolution tag.
- **The codec filter dropped untagged releases.** With every codec ticked,
  a release still needed a codec tag in its name, so `WEB-DL` releases without
  one, `AVC` releases and XviD releases disappeared. Ticking every codec now
  filters nothing, releases without a codec tag are always kept, and `AVC`
  counts as H.264.

## Improved

- **Empty results explain themselves.** When a user's own filters (cached
  only, resolution, language, codec, size, seeders) hide every result, they
  see a stream saying how many were hidden and by which filters, with a link
  to the setup page, instead of an empty list.
- The log says what each filter removed, e.g.
  `FILTERED OUT: resolution 20, language 8`.
- When Torrin reports nothing cached across a large batch, the log shows a
  sample of its response, to tell a format change from a real miss.

# Cauldron v0.9.9

## Fixed

- **Slow Prowlarr indexers threw away all Prowlarr results.** Some indexers
  (LimeTorrents, for example) leave the info hash out of search results, so
  each release's magnet has to be fetched through Prowlarr, about two seconds
  apart. Ten of those used up the time limit and every Prowlarr result was
  dropped, including ones that already had a hash. The lookups now stop at the
  time limit, and everything resolved by then is kept.

## Improved

- **Configs with a missing debrid key now say so.** Configs made by older
  versions could name a provider (often Premiumize) without an API key, which
  silently gave P2P streams only. Those users now see a stream at the top
  saying the key is missing, with a link to the setup page.
- The home page answers `HEAD` requests, so uptime monitors stop logging 405s.

# Cauldron v0.9.8

## Fixed

- **Some films returned no streams at all (HTTP 502).** Cinemeta, Stremio's
  metadata service, now redirects some titles to `cinemeta-live.strem.io`,
  and Cauldron didn't follow the redirect. It does now.
- **Premiumize and Torrin cache checks failed for popular titles** with
  "414 URI Too Long", as TorBox's did before v0.9.5, so every stream showed
  as unknown. They're now checked in batches, and a batch that fails only
  marks its own torrents as unknown. The warning is now a single short line
  instead of the whole request URL.

# Cauldron v0.9.7

## Improved

- **Much faster results in Stremio.** Searches used to wait for the slowest
  source, often Prowlarr or a rate-limited site, so results took 15–20
  seconds. Cauldron now replies after about 4.5 seconds, once the sources
  that have answered include results for the title. Comet, MediaFusion,
  Zilean, TPB and EZTV usually answer in under a second. Slower sources keep
  running in the background.
- **Repeat requests are near-instant.** The complete result set, including
  the slow sources, is cached for 30 minutes per title and episode, so the
  next request for it is answered straight from the cache, whoever makes it.
  Debrid cache status (⚡) is still checked live each time, and results from
  your own Torrin account are never shared.
- **Each public site now counts as a separate source,** so a slow one such as
  Nyaa no longer holds back fast ones such as Zilean, TPB and EZTV.

Settings, if you want to tune it: `SEARCH_SOFT_TIMEOUT_SECONDS` (4.5),
`CACHE_TTL_STREAM_SEARCH` (1800) and `SCRAPE_TIMEOUT_SECONDS` (20, the most
any one source may take). If nothing usable has arrived after 4.5 seconds,
Cauldron keeps waiting rather than returning an empty list.

# Cauldron v0.9.6

## Fixed

- **TPB results were often lost.** TPB ran up to five searches one after
  another, each allowed the full 20 seconds, so one slow response from apibay
  used up the site's whole time limit and all its results were dropped. Each
  public-site request now gets a third of the site's limit, and TPB runs three
  searches instead of five.
- **Prowlarr timeouts were logged with an empty message.** They now say the
  search timed out, and that one of Prowlarr's indexers is slow. Prowlarr
  only answers once every enabled indexer has, so limit
  `PROWLARR_INDEXER_IDS` to the fast ones.

# Cauldron v0.9.5

## Security

- **Access logs could contain a user's debrid API key.** Addon URLs from
  older versions carry the whole config, API key included, as base64 in the
  path, and the server's access log printed it in full. Short config IDs were
  printed in full too. Every form of config in a request path is now shortened
  to its first six characters, as 32-character IDs already were. If you've
  shared server logs anywhere, keep in mind they may contain such keys.

## Fixed

- **One slow public site emptied all public results.** Every public site ran
  under one shared 20-second limit, so a slow or rate-limited site (Nyaa, for
  example) made searches drop TPB, YTS and EZTV results that had already
  arrived. Each site now has its own time limit.
- **TorBox cache status failed for popular titles.** Checking 255 torrents in
  one request made the URL too long (HTTP 414), and every stream showed as
  unknown. Hashes are now checked in batches of 100.
- **Installing the bare `/manifest.json`** (skipping the setup page) gave a
  silent 404 for every title. Stremio now shows **Configure** for it instead
  of Install, and existing installs get one stream that links to the setup
  page.

## Improved

- **Sites that refuse requests are paused.** A public site answering 403 (for
  example 1337x blocked by Cloudflare) is skipped for 15 minutes, and a 429
  for as long as the site asks (at most 15 minutes). Searches get faster, and
  your server's IP is less likely to get banned for longer.
- **Gentler on Nyaa:** one query per search instead of three. It's an anime
  site that rate-limits quickly.
- **Bitsearch** uses `bitsearch.eu` directly; `bitsearch.to` redirected every
  request there.
- **Every public site can be switched off:** `TPB_ENABLED`, `X1337_ENABLED`,
  `NYAA_ENABLED`, `YTS_ENABLED`, `EZTV_ENABLED`, alongside the existing
  `BITSEARCH_ENABLED`.

## Documentation

- Rate limiting **behind Cloudflare**: add Cloudflare's IP ranges to
  `FORWARDED_ALLOW_IPS` so each visitor gets their own limit.

# Cauldron v0.9.4

## New

- **Per-IP rate limiting.** Each client IP is limited to 120 requests a
  minute (`RATE_LIMIT_PER_MINUTE`; health checks and static files don't count)
  and 20 new addon configs an hour (`RATE_LIMIT_GENERATE_PER_HOUR`). Requests
  over a limit get `429` with `Retry-After`. Counters are kept in Redis when
  it's configured, otherwise in memory. Set a limit to `0` to turn it off.
  This keeps scripts from filling the config database or getting your server
  blocked by torrent sites through repeated uncached searches.

## Self-hosting behind a reverse proxy

- Set **`FORWARDED_ALLOW_IPS`** to your proxy's address or Docker subnet (for
  Nginx Proxy Manager, the `npm_default` network's subnet) so limits use each
  client's real IP. Until it's set, requests from an untrusted proxy aren't
  limited, and Cauldron logs a warning, so a missing setting never throttles
  all your users together.

# Cauldron v0.9.3

## Improved

- **"Next episode" stays in the season pack you're watching.** Each pack
  stream now has its own Stremio binge group. When Stremio autoplays the next
  episode, it picks the same pack, which is already on your debrid service and
  starts quickly, instead of whichever stream comes first.

## Project

- The test suite no longer prints Starlette's test-client deprecation
  warning (the dev requirements now include `httpx2`).

# Cauldron v0.9.2

## Fixed

- **Real-Debrid showed every stream as "⏳ Uncached", and "Cached only"
  returned nothing.** Real-Debrid has disabled its instant-availability
  endpoint, and Cauldron read its error as "not cached". Each search also sent
  roughly one request per three torrents to that dead endpoint, counting
  against the account's rate limit. Now Cauldron makes a single request for the
  user's own Real-Debrid torrents. Ones already downloaded show as **⚡ Cached**,
  and everything else shows as **❔ Unknown**.
- **"Cached only" also emptied the list for AllDebrid,** which can't report
  cache status either. Cached only now hides torrents a provider says are
  uncached and keeps unknown ones. AllDebrid magnets already ready in the
  account show as **⚡ Cached**.
- **Season packs in nested folders** (`Show/Season 3/…`) now play the right
  episode on AllDebrid and Premiumize. Before, only top-level files were read.

## Improved

- **Replays reuse the torrent already in your account** on Real-Debrid,
  TorBox and AllDebrid, instead of adding it again each time the playback
  link expires. Accounts no longer fill up with duplicates.

# Cauldron v0.9.1

## Security

- **Private-tracker passkeys can no longer leak through Prowlarr results.**
  Cauldron used Prowlarr's magnet links as they were, and a private tracker's
  magnet (YggTorrent / YggReborn, for example) carries the account passkey
  in its tracker URL. Those magnets reached P2P users' streams and the
  `/search` API. Magnets for Prowlarr results are now always built from the
  info hash, with public trackers for public indexers only.

## Improved

- **Private indexers work through debrid.** Results from indexers Prowlarr
  marks as private are offered only through debrid, where cached torrents
  play. P2P users don't get them, since they can't be downloaded without the
  passkey.

# Cauldron v0.9.0

## New

- **Season packs work.** With **Allow season packs** on, whole-season
  torrents (`S03`, `Season 3`, `S01-S03`, `Saison 2`, `Complete Series`) are
  listed for an episode, marked **📦 Pack**. On Real-Debrid, AllDebrid,
  Premiumize, TorBox, Offcloud and Torrin, playback opens the pack and plays
  the requested episode's file, skipping samples and extras. If the pack
  doesn't contain that episode, you get a clear error instead of the wrong
  episode. P2P streams skip packs.

  Until now the setting had no effect: packs were filtered out before it was
  checked. That includes the season-pack searches Cauldron already sent to
  Prowlarr.

## Fixed

- **Films from another year slipped through.** The movie check ignored the
  catalogue year, so *Blade Runner 2049* was returned for *Blade Runner*
  (1982) and *Halloween* (1978) for *Halloween* (2018). Release years now
  have to be within one year of the catalogue year.
- **Films with a year-like number in the title were filtered out.** *Blade
  Runner 2049*, *Wonder Woman 1984* and similar lost the number from the
  search title, so their real releases were rejected.

## Self-hosting

- The compose file now uses **Redis 8**. Existing cache data loads as is,
  and the cache only holds search results anyway.

# Cauldron v0.8.2

## Improved

- **French releases are recognised.** French scene tags now count as French
  audio: TRUEFRENCH, VFF, VFQ, VFI, VF, VF2 and VOF, alongside FRENCH. A
  `MULTi.VFF` release matches both **French** and **Multi-audio**, so
  requiring French no longer drops it. VOSTFR (original audio with French
  subtitles) is deliberately not treated as French audio.

## Fixed

- **Films with punctuation in their title were filtered out.** The title
  check kept colons, question marks and similar from the catalogue title, so
  *Dune: Part Two*, *Mission: Impossible …* or *Spider-Man: Across the
  Spider-Verse* never matched release names like `Dune.Part.Two.2024`.
- Movie releases with a language tag straight after the year
  (`Oppenheimer.2023.TRUEFRENCH.1080p`, `Movie.2024.Latino.1080p`) were
  rejected unless the tag was one of a few hardcoded codes.

## Project

- The Docker image now runs on Python 3.13, and CI tests on 3.13.
- Pull requests build and smoke-test the Docker image, so a broken Dockerfile
  or Docker action shows up before merging.

# Cauldron v0.8.1

## Improved

- **Comet and MediaFusion instances are configurable.** `COMET_URL` and
  `MEDIAFUSION_URL` point Cauldron at your own instances (for example
  `http://comet:8001` on a shared Docker network). A full addon URL with a
  config path, or one ending in `/manifest.json`, also works. Set either to an
  empty value to turn that source off. Defaults are unchanged.

## Security and dependencies

- Updated dependencies, including security fixes in python-multipart,
  Starlette (via FastAPI 0.165), Jinja2 3.1.6 and cryptography 50.
  Also updated: uvicorn, httpx, pydantic, pydantic-settings, redis,
  beautifulsoup4, parsett and rapidfuzz.
- Dependabot now proposes weekly updates for Python packages, GitHub Actions
  and the Docker base image.

## Project

- Releases are created automatically: when a merge to `main` bumps the version,
  CI tags that commit, creates the GitHub release from these notes and
  publishes the versioned image. This avoids release tags that point at the
  commit before the release.

# Cauldron v0.8.0

Based on feedback from the r/StremioAddons announcement thread (including the ext.to request).

## Improved

- **Spanish/Latino and other localized releases are no longer thrown away.**
  Such releases are often named in their own language ("El Padrino 1972
  Latino" for The Godfather), and the strict title check only knew the
  English title. Results now also match Cinemeta's alternate titles, and
  sources that look up by IMDb ID (Comet, MediaFusion, Zilean, EZTV) may
  return a localized name when the release has a non-English language tag
  and the year (movies) or season/episode (series) matches.
- **Language detection reads release tags, not title words.** Short codes no
  longer match ordinary words: "El Camino" is not Greek, "Peter Pan" is not
  Punjabi, "Ben-Hur" is not Bengali. A language counts when it appears as a
  tag (after the year/resolution/episode, in brackets, in capitals, or next
  to another language code).
- **New language options: Unknown / no language tag, Dubbed**, pinned at the
  top of each list with Multi-audio. Requiring "Unknown" alongside English
  keeps the many untagged (usually English) releases that were dropped
  before.
- **Leechers** is now available as a sort option.
- **New optional Prowlarr source.** Set `PROWLARR_URL` and `PROWLARR_API_KEY`
  and Cauldron searches every indexer enabled in your Prowlarr, e.g. **EXT
  (ext.to)** through Prowlarr's FlareSolverr proxy. `PROWLARR_INDEXER_IDS`
  limits it to chosen indexers.
- Accented titles match unaccented releases (Amélie / Amelie, Pokémon /
  Pokemon).

## Fixed

- The English language filter treated "English" itself as a foreign tag.

## Documentation

- New **Privacy & Security** section in the README, linked from the setup
  page: what is encrypted and redacted, and why self-hosting gives full
  control over your keys.

---

# Cauldron v0.7.1

## Fixed

- "Add another provider" did nothing for anyone who had opened the setup page
  before upgrading. v0.7.0 still loaded `settings.js?v=6`, the same URL as
  v0.6.0, so browsers kept running their cached v0.6.0 script, which has no
  code for that button. Static files (script, stylesheet, logo) are now linked
  with a hash of their contents, so every change gets a new URL automatically.

---

# Cauldron v0.7.0

## New

- **Several debrid providers in one addon.** Add backup providers on the setup
  page, highest priority first. Every search checks all of their caches at the
  same time, and each torrent is streamed through the first provider that has
  it cached (or the first provider if none do). Streams name the provider they
  use, e.g. `Cauldron • Real-Debrid • ⚡ Cached`.
- Optional "Show a stream for each provider" mode lists every provider for
  every torrent instead of only the best one. With "Cached only", providers
  that don't have a torrent cached are left out.
- Each provider's cache check has its own 12-second limit, so one slow or
  failing provider no longer delays or breaks the whole stream list.
- `scripts/make_config.py` accepts several providers:
  `make_config.py realdebrid KEY1 torbox KEY2`.

## Compatibility

- Existing addons keep working unchanged. Their stream links now include the
  provider (`/<id>/playback/<provider>/<hash>`); the old link format still
  works and uses the addon's first provider.
- New configs also store their first provider in the old single-provider
  fields, so rolling back to v0.6.x keeps them working (with that provider only).

---

# Cauldron v0.6.0

## Improved

- Simpler, phone-friendly setup page:
  - One provider dropdown and one API key field replace six separate key
    fields. "None (direct P2P streams)" is an explicit choice and the default.
  - Choosing a debrid provider without entering its key now shows an error
    instead of silently creating a P2P addon.
  - New **Install in Stremio** button opens the Stremio app directly.
  - Language menus are opaque, one option per row, and open in place on phones.
  - Rarely changed sections (quality, codec, sorting, advanced filters) are
    collapsed, roughly halving the page length on phones.
  - Whole option boxes are tappable, every field has a proper label, and the
    create button stays reachable at the bottom of the screen.

## Security

- The finished addon URL is no longer put in the address bar (it was added as
  `?manifest=...`, ending up in browser history). It is shown on the page and
  sent with `Cache-Control: no-store`.
- API key fields are never pre-filled from the shared server settings.
- Addons created as P2P never fall back to the server-wide `TORRIN_API_KEY`.

## Fixed

- `scripts/make_config.py` produced URLs that no longer worked: it built an
  old-style base64 config, but configs are now stored in SQLite and looked up
  by ID. It now saves a real config (including `p2p`) and prints its URL.

## Removed

- The old unstyled `/configure` page; `/configure` now redirects to the setup
  page (Stremio's "Configure" button uses that path).

---

# Cauldron v0.5.2

## Security

- API keys were written to the logs in plain text. httpx logs every outbound
  request at INFO with the full URL, and Premiumize and TorBox take the API key
  as a URL query parameter. The log redaction filter only checked plain-string
  arguments, so it missed httpx's URL objects. Keys and config IDs are now
  masked in these lines too.

  If you run an instance, treat any existing container logs as containing
  your users' debrid API keys.

---

# Cauldron v0.5.1

## Fixed

- The app no longer crashes on start-up when run through `docker-compose.yml`.
  v0.5.0's compose file passes `CORS_ORIGINS=*`, which the settings loader
  tried to parse as JSON. `CORS_ORIGINS` now accepts `*`, a comma-separated
  list or a JSON list.

## Improved

- `docker-compose.yml` runs the published image
  `ghcr.io/wizaarddlabs/cauldron:${CAULDRON_VERSION:-latest}` instead of
  building on the server. `docker compose up -d --build` still builds locally.
- `scripts/upgrade-vps.sh` pulls the image (falling back to a local build) and
  warns if an override still bind-mounts `./app` over the image's code.

---

# Cauldron v0.5.0

## Security

- Config IDs (which grant use of the owner's debrid account) are shortened in
  application and access logs; API keys in provider URLs are masked.
- The Docker image runs as an unprivileged `cauldron` user.

## Improved

- All outbound requests share one pooled HTTP client, so connections are reused.
- The playback URL cache and its locks are pruned and size-capped.
- Quieter logs: debug-level per-result tracing, no `print()` output.
- Large modules split up (`stremio.py`, `aggregator.py`, public scrapers).

## Development

- CI now runs `ruff` and `pytest`, and image publishing waits for them.
- Test/lint dependencies moved to `requirements-dev.txt`.
- `docker-compose.yml` is portable; host-specific settings go in a gitignored
  `docker-compose.override.yml`. Existing servers: run
  `./scripts/upgrade-vps.sh` after pulling (see `DEPLOYMENT.md`).

---

# Cauldron v0.4.0

## Improved

- Added responsive layouts and more touch-friendly controls for mobile users.

---

# Cauldron v0.3.4

## Improved

- Refined sorting controls and applied purple accents throughout the web UI.

---

# Cauldron v0.3.3

## Fixed

- Search cache keys now reflect ranking preferences, so preference changes take effect immediately.

## Docker

- Published images use the `latest`, `0.3.3`, and `v0.3.3` tags on GitHub Container Registry.

---

# Cauldron v0.3.2

## 🔒 Security and Reliability

- Encrypted generated addon configurations at rest and strengthened configuration IDs.
- Protected shared ranking settings with an admin API key.
- Added a POST availability endpoint to keep provider keys out of request URLs.
- Failed Stremio requests explicitly when configured filtering cannot be applied.
- Added Redis readiness reporting and a Docker healthcheck.

---

# Cauldron v0.3.1

## Fixed

- Torrin now uses the documented instant-availability endpoint and correctly maps cached, uncached, and empty-object responses.
- Completed Torrin account torrents are included in searches and shown as cached for the authenticated user.
- Torrin account results are prioritized before filtering caps and preserved during deduplication.
- Added support for `H.265` and `H.264` codec notation from Torrin filenames.
- Series results are episode-filtered before debrid cache checks to reduce latency.
- Added regression coverage for Torrin cache status, account scraping, provider selection, and result ordering.

## Validation

- Full test suite passes: 16 tests.

---

# Cauldron v0.3.0

## 🔧 Improvements

- Added reliable Offcloud file-size lookup with bounded concurrent requests.
- Added strict Offcloud file-index validation for playback resolution.
- Added a working `DISABLE_CACHE` option for minimal deployments.
- Core Docker services now start by default; Zilean remains opt-in via the full profile.
- Added regression coverage for Offcloud and cache behavior.

---
# Cauldron v0.2.1

## 🐛 Fixed

- **Language Filtering Bug**: Fixed required, preferred, and excluded language filters not working correctly
- The general language filter was running before more specific required/excluded filters, causing conflicts
- Now prioritizes required/excluded language filters over the general language filter when both are set

## 🔧 Technical Changes

- Updated `app/filtering/pipeline.py` to skip general language filter when required or excluded languages are set
- Updated UI version to v0.2.1 in `app/web/index.html`

---
# Cauldron v0.2.0

## 🎉 New Features

- **Offcloud Integration**: Added support for Offcloud as a debrid provider
- **Advanced Language Filtering**: Implemented comprehensive language filtering with:
  - Required languages (must contain at least one)
  - Preferred languages (boosts ranking score)
  - Excluded languages (filters out completely)
  - Support for 44+ languages including Arabic, Bengali, Chinese, Hindi, Japanese, Korean, etc.
- **Multi-language Support**: Added pattern matching for multi/dual audio releases

## 🐛 Fixed

- **Deduplicator Bug**: Fixed deduplicator in filtering pipeline to properly handle torrents with missing info_hashes
- Previously, torrents without info_hashes were incorrectly treated as duplicates and filtered out

## 🗑️ Removed

- Removed "scrape debrid account torrents" functionality from UI and backend
- Removed "multi language" checkbox from settings UI (replaced by comprehensive language filtering)
- Cleaned up debrid client `list_user_torrents` methods across all providers

## 🔧 Enhanced

- **Ranking System**: Added preferred language bonuses to scoring algorithm
- **Language Patterns**: Expanded language pattern matching to cover all UI languages
- **Pipeline Filtering**: Enhanced filtering pipeline with three-tier language filtering system

## 📝 Technical Changes

- Updated `app/filtering/matchers.py` with comprehensive language patterns
- Enhanced `app/filtering/pipeline.py` with required/preferred/excluded language filters
- Updated `app/ranking/scorer.py` with language-based scoring
- Removed deprecated `list_user_torrents` methods from debrid clients
- Updated version to 0.2.0 in `app/config.py`
- Restored version display to UI settings page

---

# Cauldron v0.1.1

## 🐛 Fixed

- Fixed TV episodes appearing in movie stream results.
- Fixed unrelated titles appearing in series results when titles partially matched.
- Fixed `Supergirl` movie searches returning `Supergirl` TV series episodes.
- Fixed `Monster` anime searches returning `Monarch: Legacy of Monsters` results.
- Removed the IMDb-backed scraper filtering bypass.
- Comet, MediaFusion, and Zilean results now pass through the same title validation as other scrapers.

## 🔒 Filtering Improvements

- Added consistent movie title validation across all scrapers.
- Added consistent series title validation across all scrapers.
- Enforced season/episode validation for series results.
- Enforced movie year validation.
- Improved rejection of similar or partially matching titles.

## 📝 Logging

- Added debug logging for title-filter rejections.
- Added debug logging for episode-filter rejections.

## 🔧 Changed

- Updated `app/scrapers/aggregator.py`.
