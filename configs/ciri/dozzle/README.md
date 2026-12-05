# dozzle — container logs in the browser (ciri stack)

Dozzle on **ciri** (VM 150), live at `ciri:/data/stacks/dozzle/`, port
**8888**, served as **`https://logs.kaermorhen.fyi`** through the Caddy proxy
(LXC 102 on geralt). LAN + Tailscale only.

It shows live, searchable logs for every container on ciri, several at once
if you want, plus per-container CPU and memory. **It is read-only**: no
start/stop buttons, no shell, and the socket proxy in front of Docker refuses
anything except GET.

Its partner for the terminal is **lazydocker** on the ciri host, which also
covers what Dozzle doesn't: disk space, images, prune and networks. See
[docker-vm.md § Docker management tools](../../../docs/docker-vm.md#docker-management-tools).
History over time (CPU/mem/net per container) stays in Beszel.

## Files

- `compose.yaml` — verbatim copy of the live file (scp'd from the VM after
  every change, per the mirror convention in `CLAUDE.md`)
- no `.env`. The only credential is the bcrypt hash in `data/users.yml`, which
  lives in the VM only (chmod 600) and is never committed.

## Config choices

| Setting | Value | Why |
|---|---|---|
| image | `amir20/dozzle:v11.6.1` | pinned per house policy; latest stable on 2026-12-06 |
| Docker access | own `socket-proxy` (`CONTAINERS=1 ALLOW_LOGS=1 IMAGES=1 SYSTEM=1 INFO=1 EVENTS=1 POST=0`) | Dozzle never mounts the socket. Its own proxy (not Homepage's) keeps the stack self-contained, and Homepage's lacks `INFO`. **`ALLOW_LOGS=1` is required**: the linuxserver proxy denies `/containers/{id}/logs` without it, even with `CONTAINERS=1`. Dozzle's docs assume Tecnativa's proxy, which doesn't have that rule. The first deploy missed this, so the container list loaded but every log view got a 403 (fixed 2026-12-06). `IMAGES`/`SYSTEM` stop the 403s from the image-update check and the disk-usage view. Everything stays GET-only because of `POST=0` |
| `DOZZLE_REMOTE_HOST` | `tcp://socket-proxy:2375\|ciri` | the proxy is reached over `dozzle_net`, never published |
| `DOZZLE_AUTH_PROVIDER` | `simple` | logs can carry tokens and URLs, so there's a login even on the LAN |
| `DOZZLE_AUTH_TTL` | `48h` | stays logged in across browser restarts for two days |
| `DOZZLE_ENABLE_ACTIONS` / `_SHELL` | `false` | read-only by intent. Restarts happen in lazydocker or `docker compose`, which leave a trail in shell history |
| `DOZZLE_NO_ANALYTICS` | `true` | no telemetry out of the lab |
| port | `8888` | 8080 (Dozzle's default) is qBittorrent's |

## Layout (in the VM)

```
/data/stacks/dozzle/        ciri:ciri  — stack dir + compose.yaml
└── data/                   root:root  — bind mount = /data (container runs as root)
    └── users.yml           chmod 600  — bcrypt hash of the login
```

`data/` is on scsi1, so the nightly PBS backup of VM 150 covers it. Losing it
only means generating `users.yml` again.

## Deploy runbook

The user runs every step (no writes over ssh from the agent).

**1. Stack dir + compose** (from the repo, on the Mac):

```bash
ssh lab-ciri 'mkdir -p /data/stacks/dozzle/data'
scp configs/ciri/dozzle/compose.yaml lab-ciri:/data/stacks/dozzle/
```

**2. Login file** (on ciri, in `/data/stacks/dozzle`). The password comes in
through a pipe, so it never shows up in shell history or the file:

```bash
read -rsp 'Dozzle password: ' P; echo
echo "$P" | docker run -i --rm amir20/dozzle:v11.6.1 generate admin --name Admin > users.yml.tmp
unset P
sudo install -m 600 -o root -g root users.yml.tmp data/users.yml && rm users.yml.tmp
sudo head -3 data/users.yml    # expect: users: / admin: / ... password: $2a$...
```

**3. Start + verify:**

```bash
docker compose up -d
docker compose logs dozzle | tail -20        # no "connection refused" to socket-proxy
curl -s -o /dev/null -w '%{http_code}\n' http://localhost:8888/   # 200 or a redirect to /login
# The proxy really is GET-only: this POST must be refused (403), dozzle keeps running
docker run --rm --network dozzle_dozzle_net alpine:3.21 \
  wget -qS -O- --post-data= http://socket-proxy:2375/containers/dozzle/restart 2>&1 | head -1
# ...but logs are allowed: expect 200 (a 403 here means ALLOW_LOGS is missing)
docker run --rm --network dozzle_dozzle_net alpine:3.21 \
  wget -qS -O /dev/null 'http://socket-proxy:2375/containers/dozzle/logs?stdout=1&tail=1' 2>&1 | head -1
```

Then log in at `http://<LAN_PREFIX>.150:8888` and check that all containers are
listed, that logs stream, and that the stats column shows numbers.

**4. Caddy** (LXC 102 on geralt): add the `@logs` block from
[`configs/geralt/proxy/Caddyfile`](../../geralt/proxy/Caddyfile), then
`caddy validate --config /etc/caddy/Caddyfile && systemctl reload caddy`, and
scp the live file back over the repo copy (they should match).

**5. DNS:** append `<LAN_PREFIX>.102 logs.kaermorhen.fyi` to pihole-1
`dns.hosts`, then force nebula-sync (same procedure as
[proposal 016](../../../docs/proposals/016-maintainerr.md)). Check that it
resolves on both Pi-holes and that `https://logs.kaermorhen.fyi/` serves the
wildcard certificate.

**Deployed and verified 2026-12-06.** All steps passed. Checked read-only
afterwards:
- the live compose file matches this one, both containers are up, and Dozzle has no errors in its log
- `users.yml` is 600/root
- POST through the proxy is refused with 403
- `logs.kaermorhen.fyi` → `.102` on both Pi-holes, and HTTPS works with a valid certificate
- the live Caddyfile matches the repo mirror
- lazydocker 0.25.2 is installed

**Optional:** a Kuma HTTP monitor on `http://<LAN_PREFIX>.150:8888/` and a
Homepage tile.

## Upgrades

Tier 1 in [maintenance.md](../../../docs/maintenance.md). There's no data to
migrate, so a new tag plus `docker compose pull && docker compose up -d` is
enough. Prune the old image once it's signed off.
