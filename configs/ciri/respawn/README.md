# respawn (ciri)

Habit tracker and Screen Time judge from the sidequests repo, deployed as a
local-built image. Design, decisions and runbook:
[proposal 018](../../../docs/proposals/018-respawn-stamina.md).

| | |
|---|---|
| Image | `sidequests/respawn:<YYYY.MM.DD>-<commit>` — built on the Mac, `docker save`/`load`, `pull_policy: never` |
| URL | `https://respawn.kaermorhen.fyi` (Caddy on geralt LXC 102) · bare `http://<LAN_PREFIX>.150:8082` |
| State | `/data/stacks/respawn/data` → `/data`: `respawn.sqlite`, `screentime.sqlite`, `health.sqlite`, Steam state. Covered by VM 150's nightly PBS backup |
| Health | `GET /api/health` (also the image's Docker healthcheck) |
| Networks | `default` + external `n8n_n8n_net` (n8n posts to `http://respawn:8080/api/ingest/screentime`) |
| Secrets | `.env` (chmod 600): `SCREENTIME_INGEST_TOKEN` (required), `HEALTH_INGEST_TOKEN`, `STEAM_API_KEY` / `STEAM_ID` (optional) |
| Ingest | `POST /api/ingest/screentime` ← n8n ([proposal 017](../../../docs/proposals/017-screentime-ingest.md)) · `POST /api/ingest/health` ← the free **Marrow** app on the iPhone, direct via `https://respawn.kaermorhen.fyi` (018 §10). Each has its own bearer token; unset/short = that endpoint 404s |
| Auth | **none** — LAN + tailnet only; the published port bypasses Caddy |

## Upgrade

From the Mac (sidequests builds the new tag first):

```bash
docker save sidequests/respawn:<NEW_TAG> | gzip | ssh lab-ciri 'gunzip | docker load'
```

Then bump `image:` here and on ciri, and on ciri:
`cd /data/stacks/respawn && docker compose up -d`. Old images stay until
`docker image rm sidequests/respawn:<OLD_TAG>` — keep the previous one as the
rollback until the new one has run a day.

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
