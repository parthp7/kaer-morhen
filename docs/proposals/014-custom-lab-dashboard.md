# Proposal 014 — Custom lab dashboard: own page + collector, replacing Homepage's UI

> **2026-12-10:** the *qBit move* Health tile and `qbit-move.json` mentioned below
> were removed (see [scripts/ops/README.md](../../scripts/ops/README.md)).

- **Status**: **PROPOSED — 2026-11-17.** Nothing built. The Homepage overhaul
  from the same session (`custom.css`, regrouped `services.yaml`, the
  Komga/Kavita env fix) is live and stays as the working dashboard, and as the
  fallback, until §9's cutover.
- **Date**: 2026-11-17
- **Scope**: two new containers in the existing `homepage` stack on **ciri**: a
  **collector** that calls each app's API on the server side and writes JSON,
  and a **web** server that serves a static page plus that JSON behind a
  login. One new Caddy route while both dashboards run side by side, one Kuma
  push monitor. **No new tokens, no host changes**: the collector reuses
  Homepage's read-only keys, and the host-side collectors from proposal 008
  are reused unchanged.
- **Why**: Homepage's widgets fix the layout. There are no usage bars outside
  the header, cards in one row can't share a structure, and each app shows
  every value its widget has. The UI overhaul got the colours and sections
  right but cannot reach the chosen design. That design is the "Homepage
  theme options" mockup, 2026-11-17: Graphite (dark) and Daylight (warm light).
- **Decisions taken up front (2026-11-17)**: go custom rather than keep
  patching Homepage with CSS/JS (§10); run alongside Homepage until it matches
  Homepage's coverage; build in stages, Performance and Health first.
- **Decided by the human (2026-11-17)**: login is basic auth at the web
  container (§6); the name is **`dash.kaermorhen.fyi`, permanently**, during
  the side-by-side run and after it, and `home.` becomes a redirect at cutover
  (§9); the search box only filters the app rows. Still open: the stack folder
  name (§11).

Addresses use `<LAN_PREFIX>` per `CLAUDE.md`; `kaermorhen.fyi` is written in
full ([proposal 003](003-reverse-proxy.md)).

---

## 0. Execution contract

Same as proposals 005–013:

- **The human runs every command that changes state.** The agent writes
  files in the repo, hands over exact commands, and checks the result with
  read-only commands only.
- **Homepage keeps running untouched** until the cutover (§9, phase 5).
  Rolling back before that means `docker compose rm -sf dash-collector
  dash-web` plus removing the route from the Caddyfile. After the cutover,
  rolling back means pointing that one Caddy line back to `:3010`.
- **Read-only by construction**, as in 008. The collector only sends GET
  requests, plus the two logins two APIs require (Pi-hole v6 `POST /api/auth`,
  qBittorrent `POST /api/v2/auth/login`). The web container can only serve
  files. Neither container can start, stop or change anything.

## 1. What the page has to show

Exactly the mockup's three sections, in the two modes:

| Section | Cards | Shape |
|---|---|---|
| **Performance** | geralt, yennefer, ciri, Storage | name + subtitle + uptime pill; **3 labelled bars** (CPU / memory / disk) with value text; footer line (guests, containers) |
| **Health** | Uptime Kuma, Backups (PBS), Pending updates, Pi-hole, qBit move, VPN egress | one dot, one big value, one sub-line, all the same size |
| **Services** | Media, Reading, Apps, Lab tools | group card; one **row per app**: icon, name, one-line description, **one key metric**, status dot |

Header: name, an "N up · M degraded" summary pill, clock, search box (filters
the app rows; it doesn't search the web). The light/dark toggle sits in the
header on desktop and in a pinned pill on phones.

Responsive rules (it gets used on both PC and phone):
- Grids use `repeat(auto-fit, minmax(…, 1fr))`, so 4 → 2 → 1 columns with no
  breakpoints to maintain.
- Every row is at least 44 px tall (a comfortable tap target).
- Bars are 6 px tall and never shown without their value text.
- No horizontal scrolling at 360 px wide.

## 2. Reusing the existing collectors

| Piece from 008 | Reused? | How |
|---|---|---|
| `scripts/ops/*` host scripts + forced-command ssh key | **Yes, unchanged** | They still produce `media-df.json`, `qbit-move.json`, `updates.json` |
| OliveTin and its cron | **Yes, unchanged** | Keeps running those three collectors and the buttons |
| `results/` folder | **Yes** | The new collector writes to `results/dash/`. The web container serves all of `results/` (read-only) as `/data/`, so the page reads the three existing files directly |
| `homepage-results` static server | Kept for Homepage | Retired at cutover; the new web container takes over its job |
| OliveTin **as the API collector** | **No** | See below |

Why the API calls don't go through OliveTin:

1. **Blast radius.** OliveTin is a web UI that runs things. Today it holds one
   ssh key that can only trigger a whitelist of read-only words. Giving it
   every read key in the lab (about 15 of them) makes the button-pressing UI
   the most sensitive container on ciri. A collector with **no listening port
   at all** is a better place for those keys.
2. **Fit.** The two logins (Pi-hole session id, qBit cookie), TLS
   verification for PVE/PBS, timeouts and retries are a few lines each in a
   real language, and fragile as bash, curl and jq run from OliveTin's cron.
3. **Upgrades.** §7's contract tests need code that can run against
   recorded API responses. Bash collectors can't be tested that way in
   practice.

## 3. Architecture

```
                     ┌──────────── ciri : homepage stack ─────────────────────────┐
 browser ──https──▶ Caddy (LXC 202) ──▶ :3011 dash-web  (static-web-server + login)
                     │                    ├─ /           → ./dash/web  (html/css/js, fonts)
                     │                    └─ /data/      → ./results   (read-only)
                     │                                        ▲
                     │  dash-collector (no ports) ─writes──▶ results/dash/*.json
                     │     ├─ HTTPS → PVE geralt/yennefer, PBS      (read tokens)
                     │     ├─ HTTP  → Kuma, Pi-hole, *arr, Jellyfin… (read keys)
                     │     ├─ HTTP  → socket-proxy:2375 (GET only)   container states
                     │     └─ /host/proc, /host/data … (ro)          ciri's own CPU/mem/disk
                     │  OliveTin (unchanged) ─────writes──▶ results/{media-df,qbit-move,updates}.json
                     └────────────────────────────────────────────────────────────┘
```

It goes in the **existing stack** because it needs the socket proxy, the
`results/` folder and the stack's network. A separate stack would mean a
second socket proxy and cross-stack mounts. Renaming the stack is optional at
cutover (§11).

## 4. The collector

**Language: Python, standard library only** (`urllib`, `ssl`, `json`,
`concurrent.futures`). There are no pip packages, so nothing to keep updated
except the base image (`python:<stable>-slim`, tag pinned at build time per
the [image pinning policy](../maintenance.md)). It is one long-running loop.
Each source has its own interval and timeout and runs in a small thread pool,
so one slow API can't hold up the others.

**One normaliser per source.** Each source turns its app's raw response into
**our** fixed shape. The page only ever sees our shape, so an API change is
fixed in one function, never in the page.

| Card / row | Source (endpoint as Homepage v2.7.0 calls it) | Credential (existing) | Every |
|---|---|---|---|
| geralt, yennefer | PVE `GET /api2/json/nodes/<node>/status` (cpu, memory, rootfs, uptime) + `cluster/resources` (guest counts — what Homepage uses; works on standalone nodes) | `PVE_HOMEPAGE_TOKEN(_YENNEFER)` | 15 s |
| ciri | `/host/proc/stat`, `/host/proc/meminfo`, `/proc/uptime`, `statvfs` on `/host/data`, `/host/torrents` (same mounts Homepage uses) | — | 15 s |
| Storage | `results/media-df.json` (OliveTin, unchanged) + PBS `status/datastore-usage` | `PBS_HOMEPAGE_TOKEN` | 60 s |
| Backups | PBS `nodes/localhost/tasks` (last backup end time, failures in 24 h) | same | 5 min |
| Uptime Kuma | `GET /api/status-page/lab` + `/api/status-page/heartbeat/lab` | none (public status page) | 60 s |
| Pi-hole | v6: `POST /api/auth` (app password) → `sid`, then `GET /api/stats/summary` | `PIHOLE_APP_PASSWORD` | 60 s |
| Pending updates, qBit move | `results/updates.json`, `results/qbit-move.json` (OliveTin) | — | read only |
| VPN egress | container health of `gluetun`, `manga-gluetun` via socket proxy | — | 30 s |
| Status dots (all rows) | socket proxy `GET /containers/json?all=1` → state + health by name | — | 30 s |
| Jellyfin | `GET /Items/Counts`, `/Sessions` (header auth; the `/emby` routes are gone in 12) | `JELLYFIN_API_KEY` | 60 s |
| qBittorrent | `POST /api/v2/auth/login` → cookie; `GET /api/v2/transfer/info` | `QBIT_USER/PASSWORD` | 30 s |
| Radarr, Sonarr | `/api/v3/wanted/missing`, `/api/v3/queue/status` | `RADARR/SONARR_API_KEY` | 5 min |
| Prowlarr | `/api/v1/indexerstats` | `PROWLARR_API_KEY` | 5 min |
| Bazarr | `/api/episodes/wanted`, `/api/movies/wanted` | `BAZARR_API_KEY` | 5 min |
| Seerr | `/api/v1/request/count` | `SEERR_API_KEY` | 5 min |
| Immich | `/api/server/statistics` (older releases: `server-info/statistics` — §7) | `IMMICH_API_KEY` | 15 min |
| Paperless | `/api/statistics/` | `PAPERLESS_API_TOKEN` | 15 min |
| Komga, Kavita | `/api/v1/series` (count) · Kavita's library stats | `KOMGA_*`, `KAVITA_API_KEY` | 15 min |
| Pulse, Beszel, Pi-hole 2 | plain reachability (HTTP status), like `siteMonitor` today | — | 60 s |

The key metrics per app are the defaults agreed for the Homepage `fields:` fix:
- Jellyfin: movies · series
- qBit: ↓/↑ speed
- Radarr: wanted
- Sonarr: wanted · queued
- Prowlarr: grabs
- Bazarr: missing
- Seerr: pending
- Immich: photos · storage
- Paperless: total
- Komga: series
- Kavita: books

**Output:** three files written atomically (temp file, then `rename`, the
same as `collect.sh`): `results/dash/perf.json`, `health.json` and
`services.json`. Every entry carries `ok`, `updated` (ISO, IST), `stale_after`
(seconds), and either `values` or `error` (one short line). **On failure the
last good values are kept and marked as errored.** The page shows the number
greyed out with the error underneath, which is better than a blank card.
Thresholds (CPU warn 70 / bad 85 %, memory 80 / 90 %, disk and datastore
75 / 90 %) live in the collector, which sets a `level` field. The page only
colours by `level`.

**TLS to PVE/PBS: verify, don't disable.** The nodes use self-signed
certificates, and proposal 008's as-built notes record that every PVE/PBS
client needed the certificate pinned. **PVE**: mount each node's
`/etc/pve/pve-root-ca.pem` read-only and verify normally. The node
certificates list the LAN IP, so hostname checking works (pre-flight).
**PBS**: its certificate has no IP in the SAN, so **pin its SHA-256
fingerprint** (`PBS_CERT_SHA256` in `.env`) and accept exactly that
certificate. The CA files are public, so they're safe in the stack folder
(not in git, because they're host-specific).

## 5. The page

- **No build step.** One `index.html`, one `app.css`, one `app.js` (plain ES
  modules), fonts self-hosted as `woff2`. Nothing to `npm install`, so nothing
  to upgrade, and no third-party CDN. That also removes the current
  `custom.css` Google Fonts call.
- **Tokens from the chosen theme**: `custom.css`'s `--k-*` values move over
  as-is. Graphite on `[data-theme=dark]`, Daylight on `[data-theme=light]`.
  The choice is stored in `localStorage`; on first visit it follows
  `prefers-color-scheme`, falling back to Graphite.
- **Polling**: fetch the three JSON files every 15 s, plus immediately when
  the tab regains focus. Each card compares `updated` with `stale_after`; if
  stale, it shows "stale · 4 min" in the warning colour, so frozen data is
  never shown as current.
- **Links**: every row and card is a real `<a href>` to the app. Hostnames
  come from a small `links.json` in the web folder, not from the collector,
  so the page works even when the collector is down.
- **Accessibility**: real `<button>`s and `<a>`s, status shown as text as well
  as dot colour, and text contrast checked (≥ 4.5 : 1) in both modes.

## 6. Access and secrets

> **2026-12-25: basic auth replaced by a login page.** Password managers can't
> fill the browser's basic-auth popup. `dash-web` is now a small Python server
> (`dash/server/`) with a form at `/login` and a signed cookie that lasts 14 days;
> static-web-server and `DASH_BASIC_AUTH` are gone, `DASH_LOGIN` is new. The
> reasoning below for gating the container rather than Caddy still holds. Details:
> [homepage README](../../configs/ciri/homepage/README.md).

**The port problem from 008 §4 applies again.** Caddy runs in LXC 202 on
yennefer, so the page must be published on ciri's LAN IP, and basic auth
added at Caddy would leave `:3011` open. The login therefore has to be in the
web container itself:

- **static-web-server's built-in basic auth** (`SERVER_BASIC_AUTH`, a bcrypt
  hash). It's the same image the stack already runs, so no new software. It
  protects the bare port and the Caddy route alike. The browser remembers the
  login on desktop and phone. *Pre-flight check: confirm the variable name and
  hash format against the pinned 2.44.x docs.*
- **How long the login lasts** (accepted 2026-11-17): the browser keeps
  basic-auth credentials **for the browser session**. Reloads, new tabs and
  the page's own 15 s polling never prompt again. A **full browser restart**
  prompts once more, and so can iOS when it discards Safari's tab in the
  background. There's no "remember me for 30 days". A password manager that
  fills HTTP auth prompts makes that re-prompt one tap; whether Bitwarden fills
  it on iOS is to be checked in phase 3.
- If that re-prompt gets annoying, the upgrade is a small login page in the
  same container that sets a long-lived cookie. It's more code to own, so it
  isn't the default.

**Secrets**: the collector gets **the same read-only keys Homepage already
has**, through the same `.env` (`chmod 600`). No new tokens. During the
side-by-side run both containers read them. At cutover the
`HOMEPAGE_VAR_*` mappings and `HOMEPAGE_AUTH_*` go away. New `.env` entries:
`DASH_BASIC_AUTH` (htpasswd-style bcrypt line) and `DASH_KUMA_PUSH_URL`.
`.env.example` gets placeholders, as always.

## 7. Upgrades — the real cost, and how it is contained

Going custom moves one risk. With Homepage, an **API change** in an app is
usually fixed upstream, and only the **look** can break (CSS selectors aren't a
stable interface). With our own page the look is ours and won't break, but
**every API change is ours to fix**. Homepage's own source shows how often
this happens: its Immich widget carries two endpoint generations
(`server-info/*` → `server/*`), and its Jellyfin widget carries both `/emby/*`
and plain routes. We hit the second one ourselves on 2026-11-02.

What contains it:

1. **Recorded-response tests.** For each source, keep a real (sanitised)
   response under `tests/fixtures/<source>/<app-version>.json`. Each
   normaliser has a test asserting our output shape from it. These run on the
   Mac, with no network. Same discipline as proposal 010's parser
   ("run both test suites after any parser change").
2. **A live check in the weekly pass.** `docker compose exec dash-collector
   python -m dash check` calls every source once, read-only, and prints one
   line per source: `ok`, or *which field* is missing. It goes in
   [maintenance.md](../maintenance.md) right after the stack upgrades, so a
   breaking app upgrade shows up in the same session that caused it.
3. **Failures stay contained.** A broken source makes one card or row show
   its error (§4), never a blank page. Kuma's push monitor (§8) covers the
   collector as a whole.
4. **Pinned versions** for everything (base image, static-web-server). No
   frontend dependencies at all.
5. **When an app changes its API**: record the new response as a fixture,
   adapt the normaliser, run the tests, deploy. Homepage's widget source for
   the same app is a useful hint for what changed.

The expected cost is a small fix every few months, mostly Immich and the
occasional Jellyfin or Pi-hole major version, in exchange for a look that
upgrades can't change.

## 8. Monitoring the monitor

| Item | Detail |
|---|---|
| Kuma **push** `dash-collector` | The collector pushes after each full cycle (~60 s). Set the heartbeat interval to **180 s** with retries=1. A loop inside the process doesn't have the systemd timer drift that made the servarr push monitor flap (2026-10-20), but leave the 3× margin anyway |
| Kuma HTTP `dash-web` | `http://<LAN_PREFIX>.150:3011/` with Basic auth set on the monitor. Accept **401 as up** only if the monitor can't authenticate. Note the Mazanoke lesson in [uptime-kuma.md](../uptime-kuma.md): an auth wall answers 401 to everything |
| Per-source errors | Shown on the page itself, not alerted. Kuma and Beszel already alert on the services directly |
| Backups | `dash/` (code, web, fixtures) is in git. `results/dash/` is throwaway. The stack folder rides in geralt's nightly `/data` job as before |

## 9. Phases

1. **Pre-flight** (read-only): record one fixture per source from the live
   apps, confirm static-web-server's basic-auth settings, and confirm the PVE CA
   paths. The agent records the fixtures using only GETs and the two
   logins.
2. **Collector v1**, Performance + Health sources only. Tests green on
   fixtures, deployed, `results/dash/*.json` checked by hand.
3. **Page v1**, Performance + Health real; Services as links with status dots
   only. `dash-web` on `:3011`, Caddy route `dash.kaermorhen.fyi` plus a
   Pi-hole record, Kuma monitors. **Checked on the PC and on the phone, in
   both modes.**
4. **App metrics**, one source at a time (fixture → normaliser → test →
   deploy).
5. **Side-by-side run, at least 7 days**, until the new page is stable. Then
   **cutover**: `dash.kaermorhen.fyi` stays exactly as it is (it's the
   permanent name). The Caddy `home` route becomes `redir
   https://dash.kaermorhen.fyi{uri}`, so old bookmarks keep working. Remove
   `homepage` and `homepage-results` from the compose file and the
   `HOMEPAGE_*` env, repoint Kuma's `home` monitor, and add the rows to
   maintenance.md. Rollback: point the `home` route back at `:3010` and
   re-add the service from git.
6. **As-built mirroring**: compose, `.env.example` and README into
   `configs/ciri/homepage/`, and the as-built deviations recorded here.

### Pre-flight findings (2026-11-17)

These responses were recorded from the live apps with GETs only, run on ciri
with the stack's `.env` sourced on the remote side. They're kept raw in the
agent's scratch folder, **not in git**: several contain real names, IDs or
addresses, and get sanitised when they become fixtures in phase 2.

| Source | Result | What it changes in the design |
|---|---|---|
| PVE `nodes/<n>/status` ×2 | ✅ `cpu` (0–1 fraction), `memory.{used,total}`, `rootfs.{used,total}`, `uptime` (s) | — |
| PVE `cluster/resources` ×2 | ✅ per-type entries (`qemu`, `lxc`, …) | guest counts = count by `type` + `status` |
| PVE TLS | ✅ both nodes' `pve-ssl.pem` verify against `/etc/pve/pve-root-ca.pem`, and the SAN **includes the node's LAN IP** | Full verification by IP works. **Re-copy the CA after any node rebuild** (yennefer's changed on 2026-11-16) |
| PBS `status/datastore-usage`, `nodes/localhost/tasks` | ✅ `used/total/avail`; tasks have `worker_type`, `status`, `endtime`. `backup` tasks appear in the 24 h window | "last backup" = newest `worker_type == backup` |
| PBS TLS | ⚠️ self-signed, CN `pbs.kaermorhen.home.arpa`, **no IP in the SAN** | Verifying by IP would fail the hostname check, so **pin the certificate's SHA-256 fingerprint** (008 needed the same for Pulse). §4 changed |
| Kuma `status-page/lab` + `heartbeat/lab` | ✅ one group, 45 monitors; heartbeat list per monitor `{status,time,msg,ping}` | heartbeat response is **~290 KB**: poll it every 2 min, not 60 s |
| Radarr/Sonarr `wanted/missing?pageSize=1` | ✅ `totalRecords` | page size 1 keeps it tiny |
| Radarr/Sonarr `queue/status` | ✅ `totalCount`, `unknownCount`, `warnings` | — |
| Prowlarr `indexerstats` | ✅ `indexers[].numberOfGrabs` | grabs = sum |
| Bazarr `episodes|movies/wanted?length=1` | ✅ `total` | — |
| Seerr `request/count` | ✅ `pending`, `processing`, … | — |
| Jellyfin `Items/Counts` | ✅ `MovieCount`, `SeriesCount` with the `MediaBrowser Token=` header | — |
| Immich `server/statistics` | ✅ `photos`, `videos`, `usage` (bytes) | response includes user name + id, so sanitise it |
| Paperless `statistics/` | ✅ `documents_total` (`documents_inbox` is `null` here: no inbox tag set) | show total only |
| Komga `series?size=1` | ✅ `totalElements`, basic auth | — |
| Kavita `Stats/server/stats` | ✅ **works with the `x-api-key` header directly**, so no login needed (Homepage logs in first) | `seriesCount`, `totalFiles` |
| Docker `containers/json?all=1` | ✅ 41 containers; health appears in `Status` text (`(healthy)`), state in `State` | Get health from `Status`, not a separate call per container |
| ciri `/proc` | ✅ `/proc/stat`, `MemAvailable`, `/proc/uptime` readable | CPU % needs two samples: keep the previous `/proc/stat` between cycles |
| `results/*.json` (OliveTin) | ✅ unchanged shapes; times are UTC `Z` | page converts to IST |
| static-web-server 2.44.1 | ✅ `SERVER_BASIC_AUTH="user:<bcrypt>"`, built into the default image | **`$` in a bcrypt hash**: single-quote the value in `.env`, or Compose expands `$2y…` as variables |
| Pi-hole v6 `stats/summary` | ✅ (run by the human: login POST → GET → DELETE session) `queries.{total,blocked,percent_blocked}`, `gravity.domains_being_blocked` | the collector logs out with `DELETE /api/auth` only on shutdown; it reuses the `sid` until a 401, so it doesn't open a session every minute |
| qBittorrent `transfer/info` | ✅ (run by the human: login → GET → logout) `dl_info_speed`, `up_info_speed` (B/s), `connection_status` | **Cookie is `QBT_SID_8080`, not `SID`** (qBit 5 names it per port). The first attempt matched `SID=` and failed with a 403. Keep the whole cookie the server sets, whatever its name; `Referer` must match the URL (CSRF guard) |

So the only logins are Pi-hole's and qBit's (§0). Kavita's is gone.

## 10. Alternatives considered

- **Keep Homepage + `custom.js` to draw bars + `fields:` trimming.** About an
  hour of work, and it gets close to the mockup but not all the way: card
  structure stays Homepage's, and every Homepage upgrade means checking the
  CSS/JS selectors again. Still the fallback if this proposal stalls.
- **Glance** (template-based custom-API widgets). It might reach the layout
  while upstream maintains the dashboard itself. Not evaluated. It would
  replace one upstream UI with another, and the reason for going custom was
  full control of the layout.
- **Homarr**: config lives in a database, not git (rejected in 008 §10 for the
  same reason).
- **Grafana**: best at time series, wrong tool for a launcher-style status
  page; Beszel already covers the history graphs.
- **OliveTin as the API collector**: §2.

## 11. Decisions

| # | Question | Decision |
|---|---|---|
| 1 | Login style | **Basic auth** in the web container; lasts for the browser session (§6). Decided 2026-11-17 |
| 2 | Stack folder name after cutover | **Open.** Default: keep `homepage/` (no churn). Renaming to `dashboard/` costs one restart of the whole stack |
| 3 | Name | **`dash.kaermorhen.fyi`, permanent**; `home.` redirects to it after cutover. Decided 2026-11-17 |
| 4 | Search box | **Filter the app rows only**, no web search. Decided 2026-11-17 |

## 12. Resource budget

| Component | RAM (expected) | Load |
|---|---|---|
| dash-collector | ~30–50 MB | ~40 small HTTP calls/min across the lab, mostly 5–15 min intervals |
| dash-web | ~5 MB | static files |
| Removed at cutover | Homepage ~200 MB + results server | Homepage's own polling while the page is open |

Overall it uses less than today once Homepage is gone.

---

## As-built deviations

1. **Python 3.13+ rejected geralt's PVE root CA** (phase 2, 2026-11-17). The
   collector's first live `check` failed only geralt:
   `CA cert does not include key usage extension`. Since 3.13,
   `ssl.create_default_context()` sets `VERIFY_X509_STRICT`, which requires a
   keyUsage extension on a CA. geralt's CA (created at install, 2026-07) has
   none; yennefer's (re-created on 2026-11-15) does, so it passed. The Mac
   tests missed it because they run on 3.9. **Fix:** CA mode clears only that
   flag; the chain, the hostname/IP match and `CERT_REQUIRED` stay on. A
   regression test uses a throwaway CA without keyUsage. If a future Python
   tightens this further, regenerating geralt's CA (`pvecm updatecerts
   --force`) is the alternative. It also changes the CA file, so copy it to
   `dash/certs/` again afterwards.
2. **Phase 2 status (2026-11-17): deployed and verified.** `dash-collector`
   runs on ciri, healthy, `11/11 sources ok`. `results/dash/{perf,health}.json`
   are rewritten atomically and match the source UIs (Kuma 45/45, last backup
   23:33 OK, media share 91 %, 42 containers).
