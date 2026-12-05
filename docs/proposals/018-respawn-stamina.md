# Proposal 018 — respawn + stamina on ciri

Status: respawn **live** since 2026-12-03 (phases A–C verified; D/E/F
pending). **stamina was deployed the same day and then retired** — the user
decided to merge it into respawn (workouts become a respawn section; Apple
Health ingest goes to respawn too). Teardown: §9. Everything below §8 about
stamina is history, kept so the record matches what actually ran.
Requested by the user via the sidequests session (sidequests `main` cfdfa7b).
Proposal 017 (Screen Time ingest) depends on this one: its n8n workflow posts
to respawn.

## 1. What and why

Two personal apps from the sidequests repo move from the Mac to the lab so
they are reachable from the phone all day, and so respawn can receive Screen
Time snapshots from n8n (proposal 017).

| App | Image | Host port | URL |
|---|---|---|---|
| respawn | `sidequests/respawn:2026.12.03-cfdfa7b` | 8082 | `https://respawn.kaermorhen.fyi` |
| stamina | `sidequests/stamina:2026.12.03-cfdfa7b` | 8083 | `https://stamina.kaermorhen.fyi` |

## 2. Pre-flight facts (checked read-only 2026-12-03)

- Both images are **loaded on ciri** (amd64), shipped from the Mac with
  `docker save … | gzip | ssh lab-ciri 'gunzip | docker load'`. In no registry.
- Image config: user `node`, `EXPOSE 8080`, `VOLUME /data`, `DATA_DIR=/data`,
  built-in healthcheck on `/api/health` (30 s interval).
- `ciri` is uid 1000 — the same uid as `node` in the images.
- Host ports **8082 and 8083 are free** (`ss -ltn`); 8080 = qBittorrent,
  8081 = Stirling-PDF.
- Docker network **`n8n_n8n_net` exists** (n8n stack, project `n8n`).
- Docker Compose 5.6.1.
- `respawn.` / `stamina.kaermorhen.fyi` do **not** resolve yet; the live
  Caddyfile (LXC 102) has no block for them, and matches the repo mirror
  apart from placeholders.
- Per sidequests (2026-12-03): neither app needs any Linux capability; both
  write only to `/data`; the only outbound traffic is HTTPS to the Steam Web
  API from respawn. sidequests will flag any change before shipping an image.
- Hardening tested on the Mac: under `cap_drop: ALL` + `no-new-privileges`
  both images pass health, respawn accepts an ingest write, and both create
  their SQLite files.

## 3. Design

- **Stacks:** `configs/ciri/respawn/`, `configs/ciri/stamina/` mirror
  `/data/stacks/<stack>/`. `image:` pinned to the exact date-commit tag with
  `pull_policy: never`, so a wrong tag fails instead of attempting a pull.
- **State:** `./data:/data` bind mounts — the SQLite files are the only server
  state. The directories must exist and be owned by `ciri` *before* the first
  `up`, or Docker creates them as root and the app cannot start.
- **Screen Time path:** respawn also joins the external `n8n_n8n_net`, so n8n
  posts to `http://respawn:8080/api/ingest/screentime` with no host hop. The
  ingest endpoint is **never** routed through the Cloudflare Worker or any
  tunnel — the Worker only ever holds raw phone snapshots.
- **HTTPS:** required, not cosmetic — the PWAs' offline service worker needs
  a secure context. Two host blocks in the existing `*.kaermorhen.fyi`
  wildcard on Caddy (geralt LXC 102), internal DNS records like every other
  lab name.
- **Upgrades:** sidequests builds a new date-commit tag on the Mac; same
  save/load command; bump the tag in compose; `up -d`. Keep the previous
  image until the new one has run a day (rollback = old tag, `up -d`).

## 4. Risks the user accepts — read these

1. **Neither app has a login.** Anyone who can reach them can read and write
   everything: your habits, Screen Time history, Steam sessions.
2. **The published host ports bypass Caddy.** `:8082` / `:8083` on `.150`
   answer plain HTTP to the whole LAN and, through the Tailscale subnet route,
   to every tailnet device. Caddy adds TLS, not access control, so even the
   HTTPS names are open to the same audience. This is the same trade-off as
   Maintainerr (016) — but this data is more personal.
   *Possible later hardening (not in scope):* a `DOCKER-USER` nftables rule
   on ciri allowing 8082/8083 only from the proxy (`.102`) and n8n's network,
   which would make Caddy the single front door.
3. **Never public.** No Cloudflare route, no Funnel, no tunnel — for either
   app, ever. The Screen Time Worker (017) talks to n8n, never to respawn.

## 5. Backups

`/data` on ciri is scsi1, which **is** in VM 150's nightly vzdump to PBS (only
scsi2 `/mnt/ai-models` and scsi3 `/mnt/torrents` are `backup=0`). So
`/data/stacks/respawn/data` and `/data/stacks/stamina/data` are covered from
the first night, with no new job. The snapshot is crash-consistent; SQLite in
WAL mode recovers from that by design. Phase F confirms it with a PBS
file-level browse after the first night.

## 6. Runbook (the user runs every state-changing step)

### Phase A — stacks on ciri

```bash
# ciri (as ciri, NOT sudo — ownership is the point)
mkdir -p /data/stacks/respawn/data /data/stacks/stamina/data
```

```bash
# Mac, from this worktree
scp configs/ciri/respawn/compose.yaml configs/ciri/respawn/.env.example lab-ciri:/data/stacks/respawn/
scp configs/ciri/stamina/compose.yaml lab-ciri:/data/stacks/stamina/
```

```bash
# ciri
cd /data/stacks/respawn
cp .env.example .env && chmod 600 .env
openssl rand -hex 32        # → Vaultwarden "respawn ingest token" FIRST, then into .env
nano .env                   # SCREENTIME_INGEST_TOKEN=<that value>
                            # STEAM_API_KEY / STEAM_ID: paste, or leave empty (feature off)
docker compose up -d
cd /data/stacks/stamina && docker compose up -d
```

**Verify** (read-only; Claude can run these):

| Check | Command | Pass |
|---|---|---|
| A1 healthy | `docker ps --filter name=respawn --filter name=stamina --format '{{.Names}} {{.Status}}'` | both `(healthy)` after ~30 s |
| A2 ownership | `stat -c '%U %a %n' /data/stacks/*/data /data/stacks/respawn/.env` | `ciri` on both data dirs; `.env` is `600` |
| A3 state on disk | `ls /data/stacks/respawn/data /data/stacks/stamina/data` | `respawn.sqlite`, `screentime.sqlite`, `stamina.sqlite` |
| A4 LAN | Mac: `curl -s -o /dev/null -w '%{http_code}' http://<LAN_PREFIX>.150:8082/api/health` (and 8083) | `200` |
| A5 n8n → respawn | `docker exec n8n node -e "fetch('http://respawn:8080/api/health').then(r=>console.log(r.status))"` | `200` |
| A6 ingest is ON | `curl -s -o /dev/null -w '%{http_code}' -X POST http://<LAN_PREFIX>.150:8082/api/ingest/screentime` (no token) | `401` — a `404` means the token is unset/short |

**Done when** A1–A6 pass.

### Phase B — DNS (geralt host, pihole-1 only)

Same read-modify-write as proposal 015 §7 (`pihole-FTL --config` replaces
the whole array). Append two records pointing at the proxy:

```bash
P=<LAN_PREFIX>
OLD=$(pct exec 101 -- pihole-FTL --config dns.hosts)
echo "$OLD" > /root/dns.hosts.before-018                  # rollback copy
to_json() {  # pihole-FTL print format -> JSON array of strings
  sed 's/^[[:space:]]*\[//; s/\][[:space:]]*$//' | tr ',' '\n' \
  | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | grep -v '^$' \
  | awk 'BEGIN{printf "["} {printf "%s\"%s\"", (NR>1?", ":""), $0} END{print "]"}'
}
NEWJSON=$( { echo "$OLD" | to_json | python3 -c 'import json,sys; print("\n".join(json.load(sys.stdin)))'; \
             echo "$P.102 respawn.kaermorhen.fyi"; echo "$P.102 stamina.kaermorhen.fyi"; } \
           | python3 -c 'import json,sys; print(json.dumps([l for l in sys.stdin.read().splitlines() if l]))')
echo "$OLD" | to_json | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))'   # N
echo "$NEWJSON"       | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))'   # N + 2
pct exec 101 -- pihole-FTL --config dns.hosts "$NEWJSON"
```

```bash
# ciri: push to pihole-2 now instead of waiting for the hourly sync
docker compose -f /data/stacks/nebula-sync/compose.yaml run --rm sync-now
```

**Verify:** `dig +short respawn.kaermorhen.fyi @<LAN_PREFIX>.101` and `@<LAN_PREFIX>.201`
→ `<LAN_PREFIX>.102`, same for `stamina`.
**Rollback:** `pct exec 101 -- pihole-FTL --config dns.hosts "$(to_json < /root/dns.hosts.before-018)"`, then `sync-now`.

### Phase C — Caddy (geralt, LXC 102)

Add the block from the repo mirror (`configs/geralt/proxy/Caddyfile`,
section "Sidequests apps", after `@n8n`) to `/etc/caddy/Caddyfile`, with the
real LAN prefix:

```bash
pct exec 102 -- cp /etc/caddy/Caddyfile /root/Caddyfile.before-018
pct exec 102 -- nano /etc/caddy/Caddyfile
pct exec 102 -- caddy adapt --config /etc/caddy/Caddyfile > /dev/null && echo "syntax ok"
# Full validation needs CF_API_TOKEN in THIS shell: systemd's EnvironmentFile
# only reaches the service, so a bare `caddy validate` fails with
# "API token '' appears invalid" (hit 2026-12-03; proxy README documents it).
pct exec 102 -- bash -c 'set -a; . /etc/caddy/cloudflare.env; set +a; caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1 | tail -1'
# validate as root can create /var/log/caddy/access.log owned by root, and the
# service (user caddy) then dies on its next start — reset BEFORE reloading.
pct exec 102 -- chown -R caddy:caddy /var/log/caddy
pct exec 102 -- systemctl reload caddy
pct exec 102 -- systemctl is-active caddy
```

*As built 2026-12-03:* the user placed the block near the top, under
`# ---- Personal apps`, before the password-manager section; the mirror was
then re-copied from live (live is the source of truth). HTTPS 200 on both
names, TLS valid, `access.log` still owned by `caddy`, journal has 0
`CF_API_TOKEN` lines.

**Verify:** `curl -sS -o /dev/null -w '%{http_code}' https://respawn.kaermorhen.fyi/api/health`
(and stamina) → `200`; Claude re-runs the live-vs-mirror diff (must differ
only in the placeholder comment, as on 2026-12-03).
**Rollback:** restore `/root/Caddyfile.before-018`, `systemctl reload caddy`.

### Phase D — Uptime Kuma (LXC 104), group `ciri`

| Monitor | Type | Target | |
|---|---|---|---|
| `respawn` | HTTP | `http://<LAN_PREFIX>.150:8082/api/health` | 200 |
| `stamina` | HTTP | `http://<LAN_PREFIX>.150:8083/api/health` | 200 |

Added after the 2026-12-03 pihole-2 incident (§8), group `geralt` / `yennefer`:

| Monitor | Type | Target | |
|---|---|---|---|
| `pihole1-web` | HTTP | `http://<LAN_PREFIX>.101/admin/` | 200–399 (it redirects to login) |
| `pihole2-web` | HTTP | `http://<LAN_PREFIX>.201/admin/` | 200–399 |

By IP, not by name, like the other ciri monitors: a Caddy or DNS fault has its
own monitors and must not show up as the app being down.

### Phase E — phone

Open both HTTPS names on the iPhone, *Add to Home Screen*, then airplane mode
and reopen: the offline shell must load (that is the service worker, and the
reason HTTPS is required). Same check over Tailscale off the home Wi-Fi.

### Phase F — after the first night

- PBS UI → VM 150 → latest backup → File Restore → browse to
  `/data/stacks/respawn/data/` — the three SQLite files are there.
- Docs: rows in `docs/docker-vm.md` (services table) and
  `docs/uptime-kuma.md`; as-built notes in both READMEs.

## 8. Incident found during Phase B — pihole-2 web server silently off since 2026-11-23

`sync-now` failed: `dial tcp <LAN_PREFIX>.201:80: connect: connection refused`.
pihole-2 still answered DNS, but nothing listened on 80/443.

- Every nebula-sync push makes FTL re-initialise its web server (logged hourly
  in `/var/log/pihole/webserver.log`). On **2026-11-23 04:00** it did so twice,
  4 s apart; the second attempt hit `cannot bind to 80o: 98 (Address in use)`
  for all four listeners.
- The `o` (optional) suffix in `webserver.port = 80o,443os,[::]:80o,[::]:443os`
  turned that into a silent skip: FTL kept serving DNS with no web server/API,
  and never retried (FTL itself had been up since 2026-11-18).
- nebula-sync failed every hour from 2026-11-23 05:00 and its container sat
  `(unhealthy)` — nothing watches Docker health, and Kuma's `pihole2-dns`
  checks DNS only. 10 days of config (incl. this proposal's records) never
  reached pihole-2.
- **Fix (2026-12-03 ~10:05):** `pct exec 201 -- systemctl restart pihole-FTL`
  on yennefer, then `sync-now` on ciri. Verified: 80/443 listening, `/admin/`
  302, both new names resolve on `.201`.
- **Prevention:** the `pihole*-web` Kuma monitors in Phase D. Not changed: the
  `o` flags — per Pi-hole's config docs a non-optional port that fails to bind
  is fatal, so dropping `o` would trade a missing UI for a DNS outage
  (not tested here).

## 9. stamina retired (2026-12-03, same day)

User decision: stamina merges into respawn. sidequests confirmed the server
side was disposable — `stamina.sqlite` held **0 events** (read via
`/api/events`). Caveat passed on before teardown: unsynced workouts would
live only in the phone's browser storage; open stamina and tap Sync first if
any exist (sidequests imports them into respawn; event ids survive the merge).

Order (stop serving first, then delete; the user runs all of it):

1. **Kuma:** delete the `stamina` monitor (otherwise step 4 turns it red).
2. **Caddy** (geralt, LXC 102) — removes the `@stamina` block and the blank
   line after it, the same edit as the mirror:
   ```bash
   pct exec 102 -- cp /etc/caddy/Caddyfile /root/Caddyfile.before-stamina-removal
   pct exec 102 -- sed -i '/@stamina host stamina\.kaermorhen\.fyi/,/^$/d' /etc/caddy/Caddyfile
   pct exec 102 -- diff /root/Caddyfile.before-stamina-removal /etc/caddy/Caddyfile   # 5 lines removed
   pct exec 102 -- caddy adapt --config /etc/caddy/Caddyfile > /dev/null && echo "syntax ok"
   pct exec 102 -- bash -c 'set -a; . /etc/caddy/cloudflare.env; set +a; caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile 2>&1 | tail -1'
   pct exec 102 -- chown -R caddy:caddy /var/log/caddy
   pct exec 102 -- systemctl reload caddy
   ```
3. **DNS** (geralt host, pihole-1; read-modify-write as in Phase B):
   ```bash
   OLD=$(pct exec 101 -- pihole-FTL --config dns.hosts)
   echo "$OLD" > /root/dns.hosts.before-stamina-removal
   to_json() {  # same helper as Phase B
     sed 's/^[[:space:]]*\[//; s/\][[:space:]]*$//' | tr ',' '\n' \
     | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | grep -v '^$' \
     | awk 'BEGIN{printf "["} {printf "%s\"%s\"", (NR>1?", ":""), $0} END{print "]"}'
   }
   NEWJSON=$(echo "$OLD" | to_json | python3 -c 'import json,sys; print(json.dumps([h for h in json.load(sys.stdin) if not h.endswith(" stamina.kaermorhen.fyi")]))')
   echo "$OLD" | to_json | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))'   # N
   echo "$NEWJSON"       | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))'   # must be N - 1
   pct exec 101 -- pihole-FTL --config dns.hosts "$NEWJSON"
   ```
   then on ciri: `docker compose -f /data/stacks/nebula-sync/compose.yaml run --rm sync-now`.
4. **ciri:**
   ```bash
   cd /data/stacks/stamina && docker compose down
   rm -r /data/stacks/stamina
   docker image rm sidequests/stamina:2026.12.03-cfdfa7b
   ```

Repo: `configs/ciri/stamina/` deleted, Caddy mirror updated (re-diffed
against live afterwards). The 8083 port is free again.

## 7. Rollback (whole proposal)

`docker compose down` in both stacks (data stays on disk), revert Phases B and
C from their rollback copies, delete the two Kuma monitors. The images can be
removed with `docker image rm`. Nothing else in the lab depends on these
apps except the Screen Time workflow (017), which then fails its respawn POST,
leaves rows un-acked in the Cloudflare inbox, and alerts — no data loss.

## 10. Apple Health ingest — sender: Marrow (2026-12-03/04)

sidequests merged stamina into respawn (workouts are a respawn section now)
and added a second ingest endpoint. Contract: sidequests `docs/health-ingest.md`.

**Sender history.** First designed for Health Auto Export; its automations
need Premium ($1.99/mo, $6.99/yr, $24.99 lifetime in the US). The user chose
**no paid options**, so HAE support was **removed** from respawn and the
free iPhone app **Marrow** is the sender (sidequests 111c22d). A home-built
Shortcut posting daily totals was the other free candidate (proposed by
sidequests, not taken). The stack is identical for any of them.

| | |
|---|---|
| Image | **`sidequests/respawn:2026.12.04-d39e4ff`** — Marrow-ready (sidequests main d39e4ff). Smoke-tested by sidequests under `cap_drop: ALL`: 401 without token; Marrow nested metrics, rows shape and a workout all `changed`. Replaces `2026.12.03-a6ad95a`, deployed 2026-12-03, which answers **400** to Marrow's metric posts (plain-day dates) |
| Checking metric names | after a real post, `docker logs respawn` shows `respawn: health ingest {…}` with `received` / `changed` / `skipped` / `ignoredMetrics` |
| Endpoint | `POST /api/ingest/health` — same container, :8082 / `https://respawn.kaermorhen.fyi` |
| Auth | `HEALTH_INGEST_TOKEN` (bearer, ≥ 32 chars), **optional** in compose — unset = endpoint off (404). Separate from the Screen Time token so each rotates alone |
| Path | **Marrow posts directly from the phone** (LAN/tailnet, through Caddy) as JSON with the headers you configure. No Cloudflare inbox, no n8n: Marrow retries a failed run from the last good window on its next turn and re-sends the 2 days before each run, so the queue the Screen Time path needed is built into the sender |
| Body size | respawn allows 20 MB. **Caddy imposes no cap** on this host — checked live 2026-12-03: 2–5 MB POSTs reached respawn (its own 1 MB Screen Time 413 JSON came back identical via Caddy and direct) |
| State | `/data/health.sqlite` (dedup memory), inside the backed-up `./data` — present since the a6ad95a deploy |
| Unchanged | ports, networks, capabilities, Caddy, DNS |

**Done 2026-12-03** (user ran it; verified read-only): image a6ad95a shipped
with `docker save | ssh | docker load`, compose scp'd (live == repo),
`HEALTH_INGEST_TOKEN` (64 chars) in `.env` (still 600), `up -d`. Container
healthy; `/api/ingest/health` and `/api/ingest/screentime` both **401**
without a token; `health.sqlite` created; Screen Time intact (12 snapshots
kept, n8n runs `success` after the swap).

**Next** (when sidequests sends the Marrow-ready tag): bump the tag here,
ship + `up -d` as above, then set Marrow up on the phone (URL
`https://respawn.kaermorhen.fyi/api/ingest/health`, header
`Authorization: Bearer <HEALTH_INGEST_TOKEN>`) and verify a real post lands.
Then remove the old images (`…-cfdfa7b`, and `…-a6ad95a` once the new one is
verified) — each is the rollback for the next until then.

**Done 2026-12-04** (verified read-only): `2026.12.04-d39e4ff` shipped and
up (healthy, live compose == repo, health ingest 401 without a token). First
real Marrow sync: `respawn: health ingest {"status":"ok","received":83,
"changed":83,"skipped":0,"ignoredMetrics":[]}` — a 7-day backfill (Nov 27 –
Dec 3) of steps, walking/running distance, flights, active + resting energy,
exercise and stand time, heart rate, resting HR, HRV, respiratory rate, sleep
hours, plus nightly sleep summaries. Not in it: weight, VO₂ max, mindful
minutes, workouts (not selected in Marrow or no recent data). Screen Time
unaffected (n8n `success`, 13 snapshots). Old images `…-a6ad95a` and
`…-cfdfa7b` removed by the user; only `…-d39e4ff` remains.

**2026-12-04 — 69d6bdd (UI only).** Body page browses Apple Health day by day (`#/body/day/YYYY-MM-DD`); the first Marrow sync ended on 3 Dec and the page only showed today. No env, port, schema or volume change. Smoke-tested by sidequests under `cap_drop: ALL` (401 without token, Marrow post applied, a GET-only copy of the 83 live events renders 2 Dec with 0 page errors). Same ship + `up -d` routine; remove `…-d39e4ff` after verification.

**2026-12-04 — 69d6bdd verified live** (healthy, compose == repo, 401, Screen Time n8n `success`); `…-d39e4ff` removed. **e1e835d (app only; sidequests main — replaces the never-deployed branch build d559981):** Body goals per stage, a Body strip on Today, phone tab bar Today/Focus/+/Body/More; mid-week goals show "Starts Monday". No env, port, schema or volume change. Smoke-tested by sidequests under `cap_drop: ALL` with a copy of the 137 live events (401 without token, healthIngest on, no page errors).

**2026-12-04 — e1e835d verified live** (healthy, only respawn image left, compose == repo, health ingest 401 without token, PWA 200, Screen Time n8n `success`). **Phase E:** respawn added to the iPhone home screen by the user (offline check not reported yet).

**2026-12-04 — Phases E and F done.** E: the home-screen respawn opens and navigates offline (user). F: the 04:00 vzdump of VM 150 finished OK and included `scsi1` (`/data`, incremental, 13.6 GiB sent); PBS holds snapshot `vm/150/2026-12-03T22:31:07Z` with `drive-scsi1.img.fidx`, taken after respawn's `./data` existed (since 2026-12-03 09:52) — so respawn, screentime and health SQLite are backed up. File-level browse in the PBS UI is optional. Marrow: weight and VO2 max arrive once Health has them (weight is entered by hand; VO2 max is an occasional Watch estimate, not daily).

**2026-12-04 — f7d8fab (app only, sidequests main):** goal plans become imported files in the app. No env, port, volume or ingest-contract change. Replaces e1e835d.
**2026-12-04 — fe7bf23 (UI-only fix, sidequests main)** on top of f7d8fab, which ran briefly. No env, port, volume or contract change.
**fe7bf23 verified by uptime** (healthy 14 h; older images removed). **336255b (app only, sidequests main):** per-track stages and a new Today. No env, port, volume or contract change.

**2026-12-04 — compose switched to `sidequests/respawn:latest`** (user decision; deliberate exception to the pin-version rule because sidequests ships several app-only builds a day). Releases are recorded here and in the image's dated tag; compose no longer changes per release. Ship the dated tag + latest together; rollback = retag an older dated image as latest (respawn README → Upgrade). First release under it: 336255b.

**2026-12-05 — 4d6c96e: Jellyfin watch-history sync (env change).** respawn polls Jellyfin GET-only every 20 min (Users, Items), never writes; `/api/capabilities` gains `jellyfin`; new `jellyfin.sqlite`. Compose passes three new optional vars (`JELLYFIN_URL`, `JELLYFIN_API_KEY`, `JELLYFIN_USER`; all three or the sync is off). Reached by host IP `<LAN_PREFIX>.150:8096`, no shared network (as Maintainerr, 016) — verified from the respawn container 2026-12-05 (`/System/Info/Public` 200, 12.4.0). Risk accepted: Jellyfin API keys are admin-scoped, so respawn's `.env` now holds an admin-equivalent credential (still chmod 600, never printed; checked by length only).
