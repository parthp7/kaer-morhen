# Proposal 015 — Move the reverse proxy from yennefer (202) to geralt (102)

- **Status**: **Executed 2026-11-17.** LXC 102 is serving all 32 routes, and
  all 33 records on both Pi-holes point at `.102`. The Kuma monitors are moved.
  LXC 202 is stopped with `onboot 0`. Every name was verified working with 202
  off. The qBit and Jellyfin trust lists now hold `.102` only (verified
  same day). LXC 202 was destroyed 2026-12-25 (its PBS
  backups remain). **Remaining:** move `proxy` in Homepage's
  node descriptions (live `services.yaml` on ciri) from yennefer to geralt.
  The commands below are the corrected versions; the problems they fix are
  under [As-built notes](#as-built-notes).
- **Scope**: new LXC **102** `proxy` on geralt; retire LXC 202 on yennefer.
  Pi-hole `dns.hosts`, two backend trust lists, Uptime-Kuma.
- **Supersedes**: the "Why LXC 202 on yennefer" decision in
  [proposal 003](003-reverse-proxy.md) §2.

## Why

The 2026-11 yennefer SSD outage ([013](013-yennefer-ssd-replacement.md)) took
every `*.kaermorhen.fyi` name down and forced bare-IP access to apps that were
healthy on geralt the whole time. That contradicts the node split the lab now
runs on:

- **geralt = production.** Everything users touch lives here.
- **yennefer = monitoring + backups** (PBS, Beszel, Pulse) and the second
  member of the Pi-hole and Tailscale pairs. Losing it must mean "monitoring
  and backups off", nothing more.

The proxy is part of the production path, so it belongs on geralt. Its 003
rationale ("survive ciri reboots so the recovery UIs stay reachable") still
holds: it stays a separate LXC, not a compose stack on ciri.

A two-instance VRRP pair was considered and dropped as too much machinery for
the benefit. Accepted trade-off: a geralt outage takes the names down too, but
a geralt outage already takes down every app they point at, and the IP:port
URLs remain the fallback.

## Target

| Item | Value |
|---|---|
| Container | LXC **102** on **geralt**, `<LAN_PREFIX>.102`, hostname `proxy` |
| Why 102 | First free slot in geralt's core-infra band (100–109); left free since Beszel moved to 204 on 2026-07-10 |
| Rootfs | `silver-guests:4` (same as pihole-1) |
| Config | identical to 202: Caddy + `caddy-dns/cloudflare`, same `Caddyfile`, same `cloudflare.env` |
| Certificate | 102 issues its own wildcard via DNS-01 (one extra issuance, well under LE's 5/week duplicate limit) |
| Backup | covered automatically by geralt's nightly `--all` job |

## Pre-flight facts (checked read-only 2026-11-17)

- geralt runs 101, 103, 104 and VM 150. **102 is free.** Template
  `debian-13-standard_13.1-2` is present on `local`.
- 202 runs Caddy **v2.11.7** with `dns.providers.cloudflare`.
- **The repo `Caddyfile` was stale.** The live file had four routes the repo
  copy on `main` lacked: `dash`, `manga`, `books`, `sources`. **Copy the live file from
  202 (step 3), not the repo copy.** The repo is updated from 102 in step 10.
- Things on the LAN that name `.202` explicitly:
  - qBittorrent `TrustedReverseProxiesList`
  - Jellyfin `network.xml` `KnownProxies`
  - Kuma LXC 104 `/etc/hosts`: `memos` and `sure` → `.202`
  - Kuma `proxy-caddy` ping monitor
  - Pi-hole `dns.hosts`: every `*.kaermorhen.fyi` record

## Runbook

Order matters: 202 keeps serving until step 8, so every step before that can
be rolled back by doing nothing. Stale DNS caches keep hitting 202 and still
work.

### 1. Create LXC 102 (geralt host)

```bash
pct create 102 local:vztmpl/debian-13-standard_13.1-2_amd64.tar.zst \
  --hostname proxy --unprivileged 1 --features nesting=1 \
  --cores 1 --memory 512 --swap 256 \
  --rootfs silver-guests:4 \
  --net0 name=eth0,bridge=vmbr0,ip=<LAN_PREFIX>.102/24,gw=<LAN_PREFIX>.1 \
  --nameserver 1.1.1.1 \
  --onboot 1 --start 1
pct exec 102 -- timedatectl set-timezone Asia/Kolkata
```

### 2. Install Caddy + the Cloudflare plugin (inside 102)

```bash
pct enter 102
apt update && apt install -y curl ca-certificates debian-keyring debian-archive-keyring apt-transport-https gnupg
curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/gpg.key \
  | gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -fsSL https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt \
  -o /etc/apt/sources.list.d/caddy-stable.list
apt update && apt install -y caddy

caddy add-package github.com/caddy-dns/cloudflare
caddy version                                    # expect v2.11.x (202 has 2.11.7)
caddy list-modules | grep dns.providers.cloudflare   # must print
systemctl stop caddy                             # stays stopped until step 4

# The stock unit runs `caddy run --environ`, which prints CF_API_TOKEN into the
# journal at every start. Override it before the token ever lands here.
mkdir -p /etc/systemd/system/caddy.service.d
cat > /etc/systemd/system/caddy.service.d/20-no-environ.conf <<'EOF2'
[Service]
ExecStart=
ExecStart=/usr/bin/caddy run --config /etc/caddy/Caddyfile
EOF2
systemctl daemon-reload
exit
```

### 3. Copy config + token from 202 to 102 (run on the Mac)

These commands stream through the Mac's pipe. The token never lands on a disk
outside the two containers.

```bash
# Cloudflare token (chmod 600 on arrival)
ssh lab-yennefer 'pct exec 202 -- cat /etc/caddy/cloudflare.env' \
  | ssh lab-geralt 'pct exec 102 -- sh -c "umask 077; cat > /etc/caddy/cloudflare.env"'

# systemd drop-in that loads it
ssh lab-yennefer 'pct exec 202 -- cat /etc/systemd/system/caddy.service.d/10-env.conf' \
  | ssh lab-geralt 'pct exec 102 -- sh -c "mkdir -p /etc/systemd/system/caddy.service.d && cat > /etc/systemd/system/caddy.service.d/10-env.conf"'

# Live Caddyfile, verbatim
ssh lab-yennefer 'pct exec 202 -- cat /etc/caddy/Caddyfile' \
  | ssh lab-geralt 'pct exec 102 -- sh -c "cat > /etc/caddy/Caddyfile"'

# Verify all three are byte-identical
for f in /etc/caddy/cloudflare.env /etc/systemd/system/caddy.service.d/10-env.conf /etc/caddy/Caddyfile; do
  a=$(ssh lab-yennefer "pct exec 202 -- sha256sum $f" | cut -d' ' -f1)
  b=$(ssh lab-geralt  "pct exec 102 -- sha256sum $f" | cut -d' ' -f1)
  [ "$a" = "$b" ] && echo "OK   $f" || echo "DIFF $f"
done
```

Then, inside 102, fix the comments that still say 202/yennefer. These are
comments only; no route points at the proxy's own address:

```bash
pct enter 102
grep -n '202\|yennefer' /etc/caddy/Caddyfile     # review: expect header + Jellyfin comment only
sed -i 's/LXC 202 on yennefer/LXC 102 on geralt/; s/202:\/etc\/caddy/102:\/etc\/caddy/' /etc/caddy/Caddyfile
# hand-edit the Jellyfin "Add <LAN_PREFIX>.202 to Known proxies" comment → .102
```

Leave `@yennefer` (the PVE UI route) and `@pulse` (`.205`) alone. They are
backends on yennefer, not references to the proxy.

### 4. Start and get the certificate (inside 102)

```bash
systemctl daemon-reload
caddy adapt --config /etc/caddy/Caddyfile >/dev/null && echo syntax-ok
set -a; . /etc/caddy/cloudflare.env; set +a
caddy validate --config /etc/caddy/Caddyfile
chown -R caddy:caddy /var/log/caddy   # validate ran as root and created access.log as root
systemctl enable --now caddy
journalctl -u caddy --no-pager | grep -E 'certificate obtained|error'   # never paste the raw journal
journalctl -u caddy --no-pager | grep -c CF_API_TOKEN                     # must be 0
```

### 5. Test 102 directly, before any DNS change (Mac)

`--resolve` pins the name to 102 without touching DNS:

```bash
P=<LAN_PREFIX>
for app in memos jellyfin vault immich paperless sure chat qbit kuma pihole-1 geralt dash manga books; do
  printf '%-10s ' "$app"
  curl -s -o /dev/null -w '%{http_code}  %{ssl_verify_result}\n' \
    --resolve "$app.kaermorhen.fyi:443:$P.102" "https://$app.kaermorhen.fyi/"
done
```

Expect 200/30x/401 per app and `0` for SSL verify. A 502 means the backend
is unreachable from 102 (check geralt's firewall); a TLS error means the cert
isn't issued yet. Also run one browser login by name with an `/etc/hosts`
override on the Mac if you want a full round trip.

### 6. Trust 102 in the backends (before the DNS flip)

Add 102 **alongside** 202 for now. Don't replace it yet.

- **qBittorrent**: WebUI → Tools → Options → Web UI → *Trust the following
  reverse proxies list* → `<LAN_PREFIX>.102;<LAN_PREFIX>.202` → Save. Use the
  UI, not the conf file: qBit rewrites the file on exit.
- **Jellyfin**: Dashboard → Networking → *Known proxies* → add
  `<LAN_PREFIX>.102` → Save → restart the container
  (`docker compose -f /data/stacks/jellyfin/compose.yaml restart`).

Vaultwarden, CouchDB and Paperless trust headers without an IP allowlist, so
they need no change.

### 7. Flip DNS (geralt host, pihole-1 only)

`pihole-FTL --config` replaces the array wholesale, so read, rewrite, and
write back the whole thing. Reading prints the array **without quotes**, but
writing requires a JSON array of quoted strings, so convert it before writing:

```bash
P=<LAN_PREFIX>
OLD=$(pct exec 101 -- pihole-FTL --config dns.hosts)
echo "$OLD" > /root/dns.hosts.before-proxy-move          # rollback copy
NEW=$(echo "$OLD" | sed "s/$P\.202 /$P.102 /g")
echo "$OLD" | grep -o "$P\.202 " | wc -l                  # records to move (~30)
echo "$NEW" | grep -o "$P\.202 " | wc -l                  # must be 0
diff <(echo "$OLD" | tr ',' '\n') <(echo "$NEW" | tr ',' '\n')   # eyeball: only .202→.102

to_json() {  # pihole-FTL print format -> JSON array of strings
  sed 's/^[[:space:]]*\[//; s/\][[:space:]]*$//' | tr ',' '\n' \
  | sed 's/^[[:space:]]*//; s/[[:space:]]*$//' | grep -v '^$' \
  | awk 'BEGIN{printf "["} {printf "%s\"%s\"", (NR>1?", ":""), $0} END{print "]"}'
}
NEWJSON=$(echo "$NEW" | to_json)
echo "$NEWJSON" | python3 -c 'import json,sys; print(len(json.load(sys.stdin)))'   # == total before
pct exec 101 -- pihole-FTL --config dns.hosts "$NEWJSON"
```

Push it to pihole-2 now instead of waiting for the hourly run (on ciri):

```bash
docker compose -f /data/stacks/nebula-sync/compose.yaml run --rm sync-now
```

Verify both resolvers (Mac):

```bash
dig +short memos.kaermorhen.fyi @<LAN_PREFIX>.101   # .102
dig +short memos.kaermorhen.fyi @<LAN_PREFIX>.201   # .102
sudo dscacheutil -flushcache; sudo killall -HUP mDNSResponder
```

**Rollback:** `pct exec 101 -- pihole-FTL --config dns.hosts "$(to_json < /root/dns.hosts.before-proxy-move)"`
followed by `sync-now`.

### 8. Repoint Uptime-Kuma (geralt host + Kuma UI)

```bash
pct exec 104 -- sed -i 's/^<LAN_PREFIX>\.202 /<LAN_PREFIX>.102 /' /etc/hosts
pct exec 104 -- grep kaermorhen.fyi /etc/hosts          # memos + sure → .102
```

In the Kuma UI:
- `proxy-caddy` ping → `<LAN_PREFIX>.102`.
- Move `proxy-caddy` and `proxy-tls` from the yennefer group to the geralt
  group.
- Confirm `proxy-tls` and `sure` stay green and that the cert-expiry date
  shown is the *new* certificate's.

### 9. Soak, then retire 202

Watch for a day: Kuma green, Caddy access log on 102 shows LAN and tailnet
clients (`tail -f /var/log/caddy/access.log`). Then:

```bash
# yennefer host
pct set 202 --onboot 0
pct shutdown 202
```

**This is the real test of the goal.** With 202 off, every name must still
work, on LAN and over Tailscale. Re-run the step 5 loop without `--resolve`.

Remove `.202` from the qBit trust list and Jellyfin Known Proxies (step 6 in
reverse).

After a week with no surprises:

```bash
pct destroy 202 --purge
```

PBS keeps 202's last backups under its normal retention if anything turns out
to be missing.

### 10. Repo + docs (done 2026-11-17)

- `configs/yennefer/proxy` → `configs/geralt/proxy`. The Caddyfile was pulled
  from 102 (with `<LAN_PREFIX>`/`<ACME_EMAIL>` masked) and is now an exact
  mirror. The README has the move note and the two new gotchas.
- Updated: `network.md` (102 claimed, 202 retired), `uptime-kuma.md`
  (`proxy-caddy` → `.102`, both proxy monitors moved to the geralt group), a
  supersede note at the top of proposal 003, and links plus current-state
  `.202` mentions in the ciri app READMEs.
- **Left for later:** Homepage's yennefer/geralt node descriptions. The live
  `services.yaml` on ciri is ahead of the repo copy, so edit it there first,
  then mirror it.

## As-built notes

Things that went differently from the plan, all corrected in the commands
above:

1. **The Cloudflare credential was being logged.** The apt `caddy.service`
   runs `caddy run --environ`, which dumps the environment, including
   `CF_API_TOKEN`, into the journal at every start. 202 had done this since
   2026-08-12, so the credential was also in its PBS backups. Fix: the
   `20-no-environ.conf` drop-in on 102 (and on 202 until it was retired).
   The credential then in use turned out to be the account-wide **Global API
   Key**, not the scoped token that `.env.example` describes. It was replaced
   by a Zone → DNS → Edit token for `kaermorhen.fyi` only, and the Global key
   was rolled. Revoking the old credential made every leaked copy harmless,
   so journal cleanup was optional.
2. **`caddy validate` as root broke the first start.** It provisioned the
   `log` block and created `/var/log/caddy/access.log` owned by root. The
   service, which runs as `caddy`, then exited with `permission denied`.
   Fixed with `chown -R caddy:caddy /var/log/caddy`.
3. **`pihole-FTL --config dns.hosts` prints unquoted.** That output can't be
   written back as it is. The `to_json` helper converts it, and the write is
   guarded by an entry-count check (46 before = 46 after; 33 records moved).
4. Caddy came out as **v2.11.9** (202 had 2.11.7). This is a patch release in
   the same stable series, with no config change.

Verified 2026-11-17 with 202 stopped: both Pi-holes answer `.102`; 17 names
fetched from the Mac (no override) all come from `.102` with valid TLS
(200/30x/401); the 102 certificate is from Let's Encrypt YE2 and valid until
2027-02-15; Kuma (104) checks through 102.
