# respawn (ciri)

Habit tracker and Screen Time judge from the sidequests repo, deployed as a
local-built image. Design, decisions and runbook:
[proposal 018](../../../docs/proposals/018-respawn-stamina.md).

| | |
|---|---|
| Image | `sidequests/respawn:<YYYY.MM.DD>-<commit>` — built on the Mac, `docker save`/`load`, `pull_policy: never` |
| URL | `https://respawn.kaermorhen.fyi` (Caddy on geralt LXC 102) · bare `http://<LAN_PREFIX>.150:8082` |
| State | `/data/stacks/respawn/data` → `/data`: `respawn.sqlite`, `screentime.sqlite`, `health.sqlite`, `steam.sqlite`, `jellyfin.sqlite`. Covered by VM 150's nightly PBS backup |
| Health | `GET /api/health` (also the image's Docker healthcheck) |
| Networks | `default` + external `n8n_n8n_net` (n8n posts to `http://respawn:8080/api/ingest/screentime`) |
| Secrets | `.env` (chmod 600): `SCREENTIME_INGEST_TOKEN` (required), `HEALTH_INGEST_TOKEN`, `STEAM_API_KEY` / `STEAM_ID`, `JELLYFIN_URL` / `JELLYFIN_API_KEY` / `JELLYFIN_USER` (optional) |
| Outbound | Steam Web API (HTTPS) if configured; Jellyfin at `http://<LAN_PREFIX>.150:8096` (host IP, GET-only, every 20 min) if configured. The Jellyfin API key is admin-scoped |
| Log lines | `respawn: health ingest {…}` · `respawn: jellyfin sync …` / `jellyfin sync failed: <reason>` |
| Ingest | `POST /api/ingest/screentime` ← n8n ([proposal 017](../../../docs/proposals/017-screentime-ingest.md)) · `POST /api/ingest/health` ← the free **Marrow** app on the iPhone, direct via `https://respawn.kaermorhen.fyi` (018 §10). Each has its own bearer token; unset/short = that endpoint 404s |
| Auth | **none** — LAN + tailnet only; the published port bypasses Caddy |

## Upgrade

compose runs `sidequests/respawn:latest` (deliberate exception to the
pin-version rule, 2026-12-04): a release changes no file in this repo.
sidequests builds every release with a dated tag `<YYYY.MM.DD>-<commit>`;
`latest` must point at the build you want running.

```bash
# Mac — make sure latest = the new build, then ship BOTH tags
docker tag sidequests/respawn:<NEW_TAG> sidequests/respawn:latest
docker save sidequests/respawn:<NEW_TAG> sidequests/respawn:latest | gzip | ssh lab-ciri 'gunzip | docker load'
# ciri
cd /data/stacks/respawn && docker compose up -d     # recreates only if latest moved
docker images sidequests/respawn                    # the dated tag sharing latest's IMAGE ID is what runs
```

**Rollback** (keep the previous dated image on ciri until the new one has run
a day): `docker tag sidequests/respawn:<OLD_TAG> sidequests/respawn:latest &&
docker compose up -d`. **Prune** old dated tags now and then:
`docker image rm sidequests/respawn:<OLD_TAG>` — never the one sharing
latest's ID.

Always ship the dated tag with `latest`, or ciri can't tell builds apart and
the previous image is lost as a rollback.

## Gotchas

- **`./data` must be owned by `ciri` (uid 1000) before the first `up`.**
  Otherwise Docker creates it as root and the app (user `node`, uid 1000)
  cannot write its SQLite and exits.
- **The n8n network must exist.** `n8n_n8n_net` is created by the n8n stack.
  If n8n is down *and* removed, `docker compose up` here fails with
  "network n8n_n8n_net not found" — bring n8n up first. Conversely
  `docker compose down` in the n8n stack warns that the network still has
  active endpoints (respawn) and leaves it in place; that is harmless.
- **Ingest token shorter than 32 characters = ingest silently off** (respawn
  answers 404). The compose file only checks that it is set.
- Hardening: `cap_drop: ALL` + `no-new-privileges`. Verified 2026-12-03 on
  the Mac that health, an ingest write and the SQLite files all work under it.
