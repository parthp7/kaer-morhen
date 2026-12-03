# stamina (ciri)

Sidequests app, same deployment shape as [respawn](../respawn/README.md).
Design, decisions and runbook:
[proposal 018](../../../docs/proposals/018-respawn-stamina.md).

| | |
|---|---|
| Image | `sidequests/stamina:<YYYY.MM.DD>-<commit>` — built on the Mac, `docker save`/`load`, `pull_policy: never` |
| URL | `https://stamina.kaermorhen.fyi` (Caddy on geralt LXC 102) · bare `http://<LAN_PREFIX>.150:8083` |
| State | `/data/stacks/stamina/data` → `/data`: `stamina.sqlite`. Covered by VM 150's nightly PBS backup |
| Health | `GET /api/health` (also the image's Docker healthcheck) |
| Secrets | none (no `.env`) |
| Auth | **none** — LAN + tailnet only; the published port bypasses Caddy |

Upgrade and the `./data` ownership gotcha: same as respawn's README, with
`stamina` in place of `respawn`.
