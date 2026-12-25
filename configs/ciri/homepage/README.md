# homepage — lab dashboard (ciri stack)

Homepage + OliveTin + Docker socket proxy + a static results server on
**ciri** (VM 150), live at `ciri:/data/stacks/homepage/`. Design, placement
assessment, runbook and gotchas: [proposal 008](../../../docs/proposals/008-lab-dashboard.md).
Read-only by construction — nothing in this stack can restart, write or install
anything (§0, §6 there).

**Status: built and verified** (2026-09-07). All four containers run on ciri;
Caddy serves `home`, `olivetin` and `pulse`; the three collectors write real
JSON on their timers; the forced-command whitelist refuses everything else.
Pulse lives in its own LXC 205 on yennefer, outside this stack. Contract tests
E1–E3 and E5–E9 passed; **E4 (a live qBittorrent move) is still unobserved** —
it needs a large torrent to finish, and is deferred by decision rather than
pending work. That and one privilege-narrowing item are the two things to look
at later: see "Follow-ups" in
[proposal 008](../../../docs/proposals/008-lab-dashboard.md) and
[Open items](../../../docs/maintenance.md#open-items).

| Piece | Port on ciri | Behind Caddy as |
|---|---|---|
| Homepage (`ghcr.io/gethomepage/homepage:v2.2.0`) | **3010** (3000 is Sure's) | `home.kaermorhen.fyi` |
| OliveTin (`jamesread/olivetin:3000.19.0` + ssh/jq, built locally) | 1337 | `olivetin.kaermorhen.fyi` |
| socket-proxy (`lscr.io/linuxserver/socket-proxy:3.4.4`) | none | — |
| results (`joseluisq/static-web-server:2.44.0`) | none | — |

## Files

- `compose.yaml` — verbatim copy of the live file (scp'd back after every change)
- `.env.example` — placeholders for every secret; the real `.env` is VM-only, `chmod 600`
- `homepage/` — `settings.yaml`, `docker.yaml`, `widgets.yaml`, `services.yaml`,
  `bookmarks.yaml`. Secrets enter via `{{HOMEPAGE_VAR_*}}` from `.env`; addresses
  via `{{HOMEPAGE_VAR_LAN_PREFIX}}`, so these files carry no real values.
  Homepage also writes empty stubs of its own on first run
  (`custom.js`, `kubernetes.yaml`, `proxmox.yaml` — the last one
  is a commented sample, *not* where our Proxmox tokens live); they are
  deliberately untracked
- `homepage/custom.css` — the theme (tracked since 2026-11-17, see below)
- the two PVE tiles need **two different tokens**
  (`PVE_HOMEPAGE_TOKEN`, `PVE_HOMEPAGE_TOKEN_YENNEFER`) because geralt and
  yennefer are standalone nodes, not a cluster
- `olivetin/Dockerfile` — base image + `openssh-clients` + `jq`. Bump the `FROM`
  on upgrade, then `docker compose build --pull && docker compose up -d`
- `olivetin/config.yaml` — actions and ACLs. The tracked copy carries
  `<OLIVETIN_PASSWORD_HASH>`; the live one holds the argon2id hash
- `olivetin/scripts/` — `collect.sh`, `collect-updates.sh`: run one whitelisted
  word on one host over ssh, store the JSON in `results/`
- `olivetin/ssh/config.example` — host aliases; the live `config`, `id_ed25519*`
  and `known_hosts` are git-ignored and must never be committed
- host side: the dispatcher and collectors live in [`scripts/ops/`](../../../scripts/ops/)

## Theme & page layout

Two modes on Homepage's own light/dark toggle (the floating pill, bottom-right,
next to refresh and sign-out). **Graphite** is dark and the default.
**Daylight** is a warm light theme with no pure white anywhere. Each browser
remembers its own choice in localStorage. The mockup the theme was chosen
from is the "Homepage theme options" artifact (2026-11-17).

- `settings.yaml` has **no `theme:` key on purpose**: setting one hides the
  toggle. `color: slate` stays fixed only to hide the palette picker, because
  `custom.css` overrides the colours anyway.
- `custom.css` re-maps Homepage's `--color-50…900` scale per mode
  (`html.dark` / `html:not(.dark)`) and restyles cards, blocks, status dots and
  section headers with a few `--k-*` tokens. Selectors were checked against
  v2.7.0 source. **On a Homepage bump, open the page in both modes**: a renamed
  class fails silently and falls back to the stock look.
- `custom.css` is served **without auth** (it styles the login page), so keep
  addresses and anything sensitive out of it. It loads Space Grotesk and
  JetBrains Mono from Google Fonts; offline, it falls back to Manrope and the
  system monospace font.
- The page has three sections, in `settings.yaml` `layout:` order:
  **Performance** (PVE nodes, PBS, media share), **Health** (Kuma, updates,
  Pi-hole ×2), then **Services** (nested groups Media / Reading /
  Apps / Lab tools, drawn as cards with one row per app). ciri's own
  CPU/RAM/disks stay in the header `resources` widgets.
- Threshold colours come from `highlight:` blocks in `services.yaml`: node
  CPU ≥70/85 %, node memory ≥80/90 %, PBS datastore ≥75/90 % or any failed
  task, Kuma down ≥1. `customapi` tiles (media share, updates) can't
  highlight. The qBit move tile was removed 2026-12-10 (see
  [scripts/ops/README.md](../../../scripts/ops/README.md)).
- Responsive: Homepage drops to one column under 768 px. On phones the
  header widgets pair up two per row, and the controls pill stays reachable
  without scrolling to the footer.

## Custom dashboard collector (proposal 014, phase 2)

`dash/collector/` holds the collector for the custom dashboard that will
replace Homepage's UI at `dash.kaermorhen.fyi`. Design and pre-flight are in
[proposal 014](../../../docs/proposals/014-custom-lab-dashboard.md). It runs as
the `dash-collector` service in this stack.

- **What it does:** it calls every source on the server side (PVE ×2, ciri's
  own `/proc` and disks, PBS, Kuma, Pi-hole, Docker through the socket proxy,
  and OliveTin's three `results/*.json`). It writes
  `results/dash/{perf,health}.json` atomically. A failing source keeps its last
  good values, with `ok: false` and a one-line `error` beside them.
- **Keys:** it reuses Homepage's read-only keys; no new tokens. PVE is verified
  against each node's root CA (`dash/certs/{geralt,yennefer}-ca.pem`, git-ignored:
  public but host-specific, so **copy them again after a node rebuild**). PBS is pinned by
  `PBS_CERT_SHA256` because its certificate has no IP in the SAN.
- **Code:** Python, standard library only. Each app's raw response becomes our
  own fixed format through one normaliser per source (`dash/sources.py`).
- **Tests** run on the Mac with no network:
  `cd dash/collector && python3 -m unittest discover -s tests -v`. Fixtures in
  `tests/fixtures/` are real responses, trimmed and sanitised (no IPs, IDs or
  user names). **When an app changes its API:** record the new response as a
  fixture, make the test fail, fix the normaliser, run the tests again.
- **Live check** (read-only, part of the weekly pass):
  `docker compose exec dash-collector python -m dash check`. It prints one line
  per source and exits 1 if any source fails.
- **Upgrade:** bump `FROM` in `dash/collector/Dockerfile`, then
  `docker compose build --pull dash-collector && docker compose up -d dash-collector`,
  then run the check.

## Storage page (proposal 021)

`dash.kaermorhen.fyi/storage.html`: every disk, what fills it, and growth.

- **Scan:** OliveTin's `storage-scan` action runs nightly at 04:30, and is also
  the **Scan now** button. `collect-storage.sh` runs the `storage-scan` ops word
  on all three hosts at once and writes `results/storage-scan-<host>.json`,
  then `results/storage-status.json` last.
- **Merge:** `dash/storage.py` in the collector rebuilds
  `results/dash/storage.json` when the status file changes, and appends a row to
  `results/dash/storage-history.json`. **The history is the only copy** (it is
  inside ciri's nightly PBS backup). A damaged file stops the update with an
  error; it is never overwritten.
- **A host that fails** keeps its last figures. The page and the dashboard's
  status pill name it, and its row is left out of the history.
- **New disk or volume:** it shows up by itself. Add a friendly name or category
  in `DISK_NAMES` / `VOLUMES` at the top of `dash/storage.py`.
- Both files list library titles: git-ignored, behind the page's login.

## Custom dashboard page (proposal 014, phase 3)

`dash/web/` is the page at **`dash.kaermorhen.fyi`** (the permanent name), served
by the `dash-web` container on `:3011`.

- **No build step.** The page is `index.html`, `app.css` and `app.js` (plain
  JS), plus `theme.js` and `services.json`. Fonts (Inter, Space Grotesk,
  JetBrains Mono, Latin subset, OFL; licences beside them) are self-hosted in
  `fonts/`, so there are no external requests.
- **Data:** the page fetches `data/perf.json` and `data/health.json` (the
  collector's output, mounted read-only) every 15 s and when the tab regains
  focus. Each card compares `updated` with `stale_after`: stale data is greyed
  with an amber "stale · updated N min ago", an errored source shows its last
  values plus the error in red, and a fetch failure shows a banner.
- **`services.json`** is the static app catalogue: group, name, 2-letter tile,
  description, Caddy `href`, and `container` (for the status dot). It holds no
  LAN addresses; every app is linked by its `*.kaermorhen.fyi` name. Edit it to
  add or move an app (no restart; the page reloads it).
- **Modes:** Graphite (dark) and Daylight (warm light), toggled by the
  button in the header. On phones the toggle floats bottom-right. The choice is
  stored per browser; on first visit the page follows the OS setting.
- **Login:** a page at `/login`, served by `dash/server/server.py` (Python,
  standard library only). It replaced static-web-server's basic auth in 2026-12,
  because password managers can't fill that browser popup.
  - The bare port is gated too, but **log in through the https name**: the
    session cookie is `Secure`, so `http://…:3011` stays on the login page.
  - A session lasts **14 days from the login** on each device and survives
    restarts of the browser and the container. **Log out** clears this device
    only; a new `DASH_LOGIN` line logs every device out.
  - Ten wrong passwords in five minutes pause new logins for everyone until the
    oldest one expires. Devices already logged in keep working. Attempts are in
    `docker compose logs dash-web`.
  - **Change the password:** `python3 dash/server/server.py hash <DASH_USER>`
    prints the `.env` line; then `docker compose up -d dash-web`.
  - Open without a session: `/health` (for Kuma), the login page, its CSS,
    `theme.js` and the fonts. Keep anything private out of those files.
  - **Tests:** `cd dash/server && python3 -m unittest discover -s tests`
  - **Upgrade:** bump `FROM` in `dash/server/Dockerfile`, then
    `docker compose build --pull dash-web && docker compose up -d dash-web`.
- **Headers** (in `server.py`): caching is off (`no-cache`, so a deploy shows on
  the next load) and a strict content security policy only allows same-origin
  scripts, styles and fonts, with no inline code. `theme.js` is a separate file
  for that reason.
- **Release:** bump `?v=` in `index.html` when `app.js` or `app.css`
  change. It isn't strictly needed with `no-cache`, but it protects against any
  cache in between.

## Layout & ownership (in the VM)

```
/data/stacks/homepage/          ciri:ciri (1000)
├── compose.yaml  .env (600)
├── homepage/                   Homepage runs as PUID/PGID 1000 → writes logs/ here
├── olivetin/
│   ├── Dockerfile  config.yaml (600)  scripts/
│   └── ssh/  (700)             config, id_ed25519 (600), known_hosts — mounted at /home/olivetin/.ssh
└── results/                    *.json written by OliveTin (uid 1000), served read-only
```

## Upgrades

Weekly pass ([maintenance.md](../../../docs/maintenance.md)): bump the four
pins, `docker compose build --pull` (OliveTin has a `build:`), then
`docker compose pull && docker compose up -d`. Homepage re-reads `.env` only on
restart; YAML edits are live.
