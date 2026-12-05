# proxy — Caddy reverse proxy (LXC 102 on geralt)

**Status: built.** Started 2026-08-12 (wildcard cert, `memos.kaermorhen.fyi`
only); all routes are live now. Verified 2026-09-09: Caddy 2.11.4 active in
LXC 202, **27 routes** serving. Design, rationale and full runbook:
[docs/proposals/003-reverse-proxy.md](../../../docs/proposals/003-reverse-proxy.md).

**Moved 2026-11-17 from LXC 202 on yennefer to LXC 102 on geralt**
([proposal 015](../../../docs/proposals/015-proxy-move-to-geralt.md)). The
yennefer SSD outage took every name down while the apps behind them were fine.
yennefer now holds only monitoring and backups. Caddy 2.11.9, **32 routes**;
this `Caddyfile` is a byte-for-byte mirror of the live one, with only the LAN
prefix and ACME email masked.

Gives every web service a name instead of a port —
`https://jellyfin.kaermorhen.fyi` instead of `<LAN_PREFIX>.150:8096` —
identically on the LAN and over Tailscale.

## Files

| File | Live location | Notes |
|---|---|---|
| `Caddyfile` | `102:/etc/caddy/Caddyfile` | scp back here verbatim after any change |
| `.env.example` | `102:/etc/caddy/cloudflare.env` | real file chmod 600, holds the Cloudflare API token |

Unlike the ciri stacks this is not a compose stack — Caddy runs as a systemd
service from the official apt repo. The mirror rule from `CLAUDE.md` applies
the same way.

## How it works

1. Pi-hole answers `<app>.kaermorhen.fyi` with `<LAN_PREFIX>.102`
   (explicit A records in pihole-1's `dns.hosts`, synced to pihole-2 by
   nebula-sync).
2. Caddy terminates TLS on `.102` using a single wildcard
   `*.kaermorhen.fyi` certificate from Let's Encrypt, and dispatches on
   the `Host` header to the right backend `IP:port`.
3. The certificate is obtained and renewed over **DNS-01** — a TXT record
   written through the Cloudflare API. No inbound port forward exists, and
   nothing here is reachable from the internet.
4. Remotely, the same names resolve through the tailnet subnet route
   (`tailscale-1`, or `tailscale-2` on failover) via split DNS for
   `kaermorhen.fyi`.

The old `<IP>:<port>` URLs keep working and are the fallback whenever the proxy
or geralt is down — don't retire them. A yennefer outage does **not** affect
the names.

## Common operations

```bash
pct enter 102

caddy adapt --config /etc/caddy/Caddyfile       # syntax check, no token needed
systemctl reload caddy                          # zero-downtime

# Full validation needs the token in THIS shell — systemd's EnvironmentFile
# applies to the service only, so a bare `caddy validate` reports
# "API token '' appears invalid" even when the file is perfect.
set -a; . /etc/caddy/cloudflare.env; set +a
caddy validate --config /etc/caddy/Caddyfile
chown -R caddy:caddy /var/log/caddy             # validate (as root) may create the log as root
journalctl -u caddy -f                          # cert issuance / renewal
caddy list-modules | grep cloudflare            # plugin still present?
```

## Adding a service

1. Add a `@name host …` + `handle` pair to the `Caddyfile`, validate, reload.
2. Add an A record → `<LAN_PREFIX>.102` on **pihole-1 only**, passing the
   *whole* `dns.hosts` array (`pihole-FTL --config` replaces, never appends).
   Reading prints the array **unquoted**, but writing requires JSON with
   quoted strings. Convert it before writing it back
   (`to_json` in [proposal 015](../../../docs/proposals/015-proxy-move-to-geralt.md) step 7).
3. Force the sync: `docker compose -f /data/stacks/nebula-sync/compose.yaml
   run --rm sync-now` on ciri.
4. scp the Caddyfile back into this repo.

No new certificate is needed — the wildcard already covers it.

## Gotchas

- **The stock unit logs the Cloudflare token.** The apt `caddy.service` runs
  `caddy run --environ`, which dumps the full environment into the journal at
  every start, including `CF_API_TOKEN` from `cloudflare.env`. 202 did this
  from 2026-08-12 until the 2026-11-17 move, and the credential was rotated
  then. 102 carries a drop-in, `caddy.service.d/20-no-environ.conf`, that
  re-declares `ExecStart` without the flag. **Any rebuild needs it.** To
  check: `journalctl -u caddy | grep -c CF_API_TOKEN` must print 0.
- **`caddy validate` as root can break the next start.** It provisions the
  `log` block and creates `/var/log/caddy/access.log` owned by root. The
  service, which runs as `caddy`, then dies with `permission denied`.
  `chown -R caddy:caddy /var/log/caddy` fixes it.
- **`apt upgrade` drops the DNS plugin.** The apt package ships the stock Caddy
  binary; `caddy add-package github.com/caddy-dns/cloudflare` replaced it with
  a custom build. Re-run that command after every Caddy upgrade and confirm
  with `caddy list-modules`. If you don't, renewals fail roughly 30 days later
  with "no solvers available" — far enough from the upgrade to be baffling.
- **The wildcard covers one label only.** `*.kaermorhen.fyi` matches
  `sonarr.kaermorhen.fyi` but **not** `a.b.kaermorhen.fyi`. Keep service
  names flat — one label, no dots inside them.
- **`Host`-sensitive backends are sensitive in opposite directions.** Ollama
  rejects a foreign `Host` and needs `header_up Host {upstream_hostport}`
  (set in the `Caddyfile`). qBittorrent is the reverse: the same rewrite made
  its CSRF guard reject every POST, because that guard compares the browser's
  `Referer`/`Origin` against the target origin. Symptom to recognise — the
  login *page* loads fine by name (a plain `GET`), then the login itself 401s,
  so it looks like the proxy works and the app is broken. Fixed 2026-08-25 —
  first by trusting the proxy inside qBit, then by dropping the rewrite here;
  see proposal 003 §7. Do not add a `Host` rewrite to a new backend by reflex.
- **A backend that reads `X-Forwarded-*` needs to be told to trust this proxy**
  — qBittorrent's "Trust the following reverse proxies list", Jellyfin's Known
  Proxies. Until it is, every client looks like `<LAN_PREFIX>.102`: logs name
  the proxy instead of the user, and any per-IP rate limit or ban applies to
  everyone arriving by name at once.
- **Upload-heavy backends** (Immich, Paperless, CouchDB) need
  `request_body { max_size 0 }` or large uploads fail at Caddy's default limit.
- **Some apps need their own config updated** to trust the new hostname —
  `PAPERLESS_URL` for Paperless, allowed-hosts for Sure, Known Proxies for
  Jellyfin. Full list in the proposal, §7.
