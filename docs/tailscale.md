# Remote access — Tailscale subnet router

As-built runbook, implemented 2026-07-13. (The pair was briefly
`tor-lara`/`tor-zireael` — reverted the same day with the lore-naming
rollback; LXCs keep functional names, see [network.md](network.md).)
The remote-access piece from [Proposal 001 §4](proposals/001-initial-infrastructure-plan.md),
claiming the **LXC 203** slot reserved in [network.md](network.md). One
container runs `tailscaled` advertising the whole LAN (`<LAN_PREFIX>.0/24`) to
the tailnet, so every tailnet device (phone, laptop) reaches every service —
ciri's docker apps, the Proxmox UIs, Kuma, Beszel — by its real IP, with
nothing installed on the services themselves. Split DNS makes
`*.kaermorhen.internal` names resolve remotely through the Pi-holes.

Addresses use the `<LAN_PREFIX>` placeholder per `CLAUDE.md` and the
last-octet convention from [network.md](network.md).

## Architecture

| Piece | Value |
|---|---|
| Container | LXC **203** on **yennefer**, `.203`, hostname `tailscale-1`, rootfs `local-lvm:4` |
| Warm standby | LXC **103** `tailscale-2` on **geralt**, `.103` — same profile & config, route approved with tailscale-1 primary (built 2026-07-13, see dated section) |
| Profile | Debian 13, unprivileged, `nesting=1` (for systemd, not tailscaled — see gotchas), 1 core, 512 MB RAM / 256 MB swap, `onboot=1`, `/dev/net/tun` passed through via `--dev0` |
| Container nameserver | `1.1.1.1` — infra-tier convention ([dns.md](dns.md)): the box remote DNS flows *through* must not depend on the Pi-holes to boot |
| App | tailscaled from the official Tailscale apt repo (Debian trixie channel); updates manual via `apt` (house policy — nothing auto-updates) |
| Tailnet role | subnet router: `--advertise-routes=<LAN_PREFIX>.0/24`, `--accept-dns=false`, default SNAT on |
| Admin console | route approved; **key expiry disabled**; split DNS `kaermorhen.internal` + `kaermorhen.fyi` (added 2026-08-21, see next steps) → `.101`, `.201` |
| Monitoring | Uptime-Kuma ping monitor on `.203` (LAN-side liveness; see design notes for what it can't see) |
| Backups | covered by yennefer's nightly 04:30 `--all 1` PBS job automatically; node identity lives in `/var/lib/tailscale` and travels with the container |

## Design notes

- **Why a subnet router, not Tailscale-per-guest**: one install grants the
  tailnet the entire LAN — services keep zero remote-access config, and new
  stacks on ciri are remotely reachable the moment they exist. Per-guest
  Tailscale would re-create the agent-sprawl this design avoids.
- **Why Tailscale at all**: the Boa/GPON router can't be scripted and may be
  behind CGNAT — anything needing an inbound port forward (plain WireGuard,
  Headscale) is fragile-to-impossible here. Tailscale is outbound-only.
- **SNAT stays on** (the default): LAN devices see subnet-routed traffic as
  coming from `.203`, so no LAN device needs a return route. Cost: Pi-hole
  dashboards attribute all remote clients' queries to `tailscale-1` — accepted.
- **`--accept-dns=false` on the router itself**: tailnet DNS settings will
  point at the Pi-holes *via this container's route* — the router taking its
  own advertised DNS is a loop waiting for a bad moment. It keeps `1.1.1.1`
  like the other infra LXCs.
- **Split DNS failure domain**: remote name resolution (and remote everything)
  depends on this one container on yennefer, while most services live on
  geralt — a yennefer reboot takes remote access down. Addressed by the
  `tailscale-2` warm standby (built 2026-07-13, dated section below);
  automatic failover proven in the same day's outage drill.
- **What Kuma can't see**: a ping monitor on `.203` proves the LXC is alive,
  not that the tailnet path works — the real end-to-end check is a tailnet
  device off-LAN. The Tailscale admin console's machine "last seen" is the
  outside view.

## Runbook (as executed)

### 1. Create the container (yennefer)

Same template as the Pi-holes, already on both nodes.

```bash
pct create 203 local:vztmpl/debian-13-standard_13.1-2_amd64.tar.zst \
  --hostname tailscale-1 --unprivileged 1 --features nesting=1 \
  --cores 1 --memory 512 --swap 256 \
  --rootfs local-lvm:4 \
  --net0 name=eth0,bridge=vmbr0,ip=<LAN_PREFIX>.203/24,gw=<LAN_PREFIX>.1 \
  --nameserver 1.1.1.1 \
  --onboot 1 --start 1
```

(`nesting=1` is for Debian's systemd, not tailscaled — the container was
first built without it and warned at every start; see gotchas. Added
post-build via `pct set 203 --features nesting=1`, folded into the create
command above for the next build.)

### 2. Pass through `/dev/net/tun` (yennefer)

tailscaled wants a kernel TUN device; an unprivileged LXC doesn't get one by
default. PVE ≥ 8 does this cleanly as a device passthrough — no raw
`lxc.cgroup2.devices.allow` lines in the conf:

```bash
pct set 203 --dev0 /dev/net/tun
pct reboot 203
pct exec 203 -- ls -l /dev/net/tun   # crw-rw-rw- 10,200
```

### 3. Install Tailscale (inside the container)

Official repo, Debian 13 "trixie" channel:

```bash
pct enter 203
apt update && apt install -y curl ca-certificates
curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg \
  -o /usr/share/keyrings/tailscale-archive-keyring.gpg
curl -fsSL https://pkgs.tailscale.com/stable/debian/trixie.tailscale-keyring.list \
  -o /etc/apt/sources.list.d/tailscale.list
apt update && apt install -y tailscale
```

### 4. Enable forwarding (inside the container)

Both sysctls are per-network-namespace (same story as Kuma's
`ping_group_range`), so this touches nothing on the host:

```bash
cat > /etc/sysctl.d/99-tailscale.conf <<'EOF'
net.ipv4.ip_forward = 1
net.ipv6.conf.all.forwarding = 1
EOF
sysctl -p /etc/sysctl.d/99-tailscale.conf
```

### 5. Bring it up (inside the container)

```bash
tailscale up --advertise-routes=<LAN_PREFIX>.0/24 --accept-dns=false
```

Prints an auth URL — open it in a browser, log in to the tailnet. The flags
are persisted in tailscaled state; they don't need repeating on restarts.

### 6. Admin console (https://login.tailscale.com/admin)

- **Machines → tailscale-1 → Edit route settings** → approve
  `<LAN_PREFIX>.0/24`. Until approved, the advertisement does nothing.
- **Machines → tailscale-1 → … → Disable key expiry** — otherwise remote
  access silently dies when the node key expires (~180 days), likely
  discovered while traveling. Do the same for any always-on device.
- **DNS → Nameservers → Add nameserver → Custom**: `<LAN_PREFIX>.101`,
  **Restrict to domain** `kaermorhen.internal`; repeat for `<LAN_PREFIX>.201`.
  Remote clients now resolve internal names through the Pi-holes over the
  subnet route; all other queries stay on the client's normal resolver.

### 7. Wiring

- **Uptime-Kuma** (`http://<LAN_PREFIX>.104:3001`): Ping monitor for `.203`,
  60 s, default ntfy — Kuma sits on geralt, so this survives a yennefer-side
  view loss and vice versa per the watcher split.
- **pihole-1**: add `tailscale-1.kaermorhen.internal` → `.203` to `dns.hosts`
  (nebula-sync propagates to 201 within the hour) — keeps the
  [dns.md](dns.md) registry rule "every network.md entry has a name".
- **network.md**: bold the 203 entry in yennefer's band table (built + date).

## Gotchas hit (and the fixes)

- **Services unreachable by LAN IP from the phone even though `tailscale
  status` on tailscale-1 looked healthy** — the route was advertised but never
  **approved** in the admin console (step 6's first bullet had been skipped).
  The two states are easy to conflate and nothing shouts about it:
  `tailscale debug prefs` showing `AdvertiseRoutes: [<LAN_PREFIX>.0/24]` only
  proves the container's half. The control-plane truth is
  `tailscale status --json` → `Self.AllowedIPs` / `Self.PrimaryRoutes`: the
  `/24` appears in both **only after console approval** (before it, only the
  node's own `100.x/32`). Fix: Machines → tailscale-1 → Edit route settings →
  enable the route; propagates to connected clients in seconds.
- **Warning at every container start when built without `nesting=1`.**
  tailscaled itself doesn't need nesting, but Debian 13's systemd in an
  unprivileged LXC wants it (PVE recommends nesting for any unprivileged
  container running systemd). Fixed with `pct set 203 --features nesting=1`;
  the create command above now includes it. Same trade-off as the Pi-holes
  and Kuma, which were built with it from day one.
- **Tailscale connected, every service unreachable, from a remote network
  that uses the same subnet as home** (hit 2026-11-09, MacBook on a
  different city's ISP router). `<LAN_PREFIX>.0/24` is a common consumer
  router default, so the visited network handed out an address in the
  *same* `/24`. macOS then holds two `/24` routes — the Wi-Fi one on `en0`
  and the subnet route on `utun` — and the local one wins, so traffic to
  ciri, the Proxmox UIs, and the Pi-holes leaves via Wi-Fi and dies. Split
  DNS dies with it (its nameservers `.101`/`.201` sit inside the clashing
  range), so names fail too, not just IPs. Tailscale itself is healthy,
  which makes it confusing: `tailscale status` is clean, tailscale-1 is
  primary for the `/24`, `tailscale ping tailscale-1` answers.
  - **Diagnose** (on the Mac): `tailscale netcheck` prints `self=` /
    `gw=` in the overlapping range; `route -n get <LAN_PREFIX>.150` shows
    `interface: en0` instead of `utun<N>`; `netstat -rn -f inet` lists the
    `/24` twice.
  - **Workaround A, quickest**: switch to the phone hotspot (iPhone
    hands out `172.20.10.x`, no clash).
  - **Workaround B, stay on this Wi-Fi**: two `/25`s through the tunnel
    beat the local `/24` (longest prefix wins). The visited network's
    gateway and the Mac's own address keep their `/32`s on `en0`, so
    internet access survives; only other devices on the visited LAN become
    unreachable. Find the interface with
    `netstat -rn -f inet | grep 100.64/10`, then:
    ```bash
    sudo route -n add -net <LAN_PREFIX>.0/25   -interface utun<N>
    sudo route -n add -net <LAN_PREFIX>.128/25 -interface utun<N>
    # undo: same commands with `delete`
    ```
    These routes don't persist: they're lost on a network change or a
    Tailscale restart.
  - **Real fix**: move the home LAN off a common default prefix. This is
    the next networking item, see [network.md → Next steps](network.md#next-steps).
    Tailscale 4via6 (advertise an IPv6-mapped copy of the `/24`) would also
    work without renumbering, but every service would need an awkward
    `<ip>-via-<site>` name, and both routers would need changes.

Known sharp edges (not hit, kept for the next build):

- **Testing from the home Wi-Fi proves nothing** — a client on both the
  tailnet and the LAN reaches services directly. Always verify from LTE with
  Wi-Fi off.
- **Linux clients default to `--accept-routes` off** (mobile/macOS accept
  subnet routes automatically) — a future Linux laptop needs
  `tailscale set --accept-routes`.
- **`tailscale up` may warn about UDP GRO forwarding** (suggests `ethtool -K`
  tuning). That targets physical NICs; the LXC veth usually rejects it, and at
  residential-uplink throughput it's a performance nicety, not correctness.

## Warm standby — tailscale-2 (built 2026-07-13)

Same runbook, run on **geralt** as LXC **103** (`.103` — mirrors tailscale-1's
203 per the pair rule in [network.md](network.md), slot freed by the Kuma
renumber the same day): advertising the same `/24`, `--accept-dns=false`,
key expiry disabled. Deviations & findings:

- **rootfs initially landed on `local-lvm`** — the yennefer create command
  was reused verbatim, but geralt guests live on `silver-guests`. Fixed
  same day with
  `pct stop 103 && pct move-volume 103 rootfs silver-guests --delete 1 && pct start 103`;
  tailscaled came back clean.
- **Route approved rather than left disabled**: the original warm-standby
  plan was a manual console flip, but the route got enabled alongside
  tailscale-1's. Control designates one router primary (its `PrimaryRoutes`
  carries the `/24`; the other's is empty) with the twin approved-but-idle
  — and this turned out to give **automatic failover, proven on the
  Personal plan** (see the failover test below).
- **Cosmetic health warning** on both routers now — "Some peers are
  advertising routes but --accept-routes is false": each router sees the
  other's advertisement. A subnet router must not accept the very route it
  advertises; ignore it.
- **Wiring**: `tailscale-2.kaermorhen.internal` → `.103` set on pihole-1
  and synced to both (done 2026-07-13). Kuma ping monitor on `.103` still
  pending.

## Failover test (2026-07-13 yennefer outage drill)

Clean `shutdown -h now` on yennefer (taking tailscale-1, pihole-2, PBS, and
the Beszel hub down at once), phone on LTE watching memos. Results:

- **Automatic failover: PASS, on the Personal plan** — control promoted
  tailscale-2 to primary (`PrimaryRoutes` gained the `/24`) fast enough
  that memos kept loading from LTE; no console action, no perceptible gap.
  The "failover is Premium-only" assumption was wrong in practice.
- **No failback (by design)**: after yennefer returned, the route **stayed
  on tailscale-2** — tailscale-1 rejoined as the idle standby. Tailscale
  doesn't preempt; the route lives wherever it last fled until *that*
  router fails. Symmetric and harmless — don't "fix" it.
- Kuma fired all five expected ntfy alerts (yennefer, pihole-2 DNS,
  beszel-hub, PBS, tailscale-1) and recovery followed `onboot=1` with no
  hands. Pi-hole node-failover results: [dns.md](dns.md); the WoL verdict
  from the same drill: [hardware-inventory.md](hardware-inventory.md).

## Verification (read-only)

```bash
# yennefer
pct status 203
pct config 203                                   # dev0 tun, onboot, .203, no nesting
pct exec 203 -- tailscale status                 # self + peers, no Health warnings
pct exec 203 -- tailscale status --json | grep -A3 AdvertisedRoutes
pct exec 203 -- sysctl net.ipv4.ip_forward net.ipv6.conf.all.forwarding   # both 1
pct exec 203 -- systemctl is-active tailscaled
pct exec 203 -- free -m
```

From a tailnet device **off the LAN** (phone on LTE, Wi-Fi off):

- `http://<LAN_PREFIX>.150:5230` (memos by IP) loads → subnet route works
- `http://ciri.kaermorhen.internal:5230` loads → split DNS works
- Proxmox UIs at `https://<LAN_PREFIX>.21:8006` / `.22:8006` reachable

Verified 2026-07-13: container running with the profile above (`dev0` tun,
`nesting=1`, `onboot=1`), tailscaled active and online, both forwarding
sysctls = 1, prefs advertising `<LAN_PREFIX>.0/24` with `CorpDNS=false`;
after route approval the `/24` shows in `Self.AllowedIPs` **and**
`Self.PrimaryRoutes`, health empty. End-to-end from phone on LTE: memos by
IP (`.150:5230`) loads. `tailscale-1.kaermorhen.internal` → `.203` answered by
both Pi-holes (record set on pihole-1, nebula-sync propagated to 201).
Split-DNS name path verified from LTE same day (`ciri.kaermorhen.internal`).

SSH client path verified 2026-07-13: MacBook joined the tailnet (macOS
accepts subnet routes automatically — no `--accept-routes` needed) and SSH
to the nodes over the subnet route works from LTE with the existing
`ssh lab-<name>` config unchanged; no server-side changes were made.

Twin verified 2026-07-13: `tailscale-2` running as 103 on `.103` (`dev0`
tun, `nesting=1`, `onboot=1`), tailscaled active and online, both
forwarding sysctls = 1, advertising the `/24` with `CorpDNS=false`, route
approved with tailscale-1 primary, key expiry disabled on **both** routers
(`KeyExpiry: None` in `tailscale status --json`). Post-fixes re-verified
same day: rootfs on `silver-guests`, tailscaled active after the move,
`tailscale-2.kaermorhen.internal` → `.103` from both Pi-holes.

## Clients — iPhone (set up 2026-12-02)

Goal: Tailscale stays connected all the time, but only lab traffic goes
through it. Only the `<LAN_PREFIX>.0/24` subnet route, tailnet `100.x`
addresses, and `kaermorhen.fyi` / `kaermorhen.internal` lookups go home.
All other browsing and DNS use the phone's own connection (Wi-Fi or LTE),
not the home router or the Pi-holes. This is how the tailnet is already
designed (split routes + split DNS). The phone only needs to not override
it.

| Where | Setting | Why |
|---|---|---|
| Admin console → DNS | **No global nameservers**. Every Pi-hole entry is **restricted to a domain** (`kaermorhen.fyi`, `kaermorhen.internal` → `.101`, `.201`) | An unrestricted nameserver would send every lookup home |
| Admin console → DNS | **Override local DNS: off** | If on, all lookups go to tailnet nameservers |
| iPhone → Tailscale app | **Exit Node: None** | An exit node sends all internet traffic home (full tunnel) |
| iPhone → Tailscale app | **Use Tailscale DNS settings: on** | Split DNS needs it. With the two settings above, it only affects the two lab domains |
| iPhone → Tailscale app → Settings | **VPN On Demand: on** (Wi-Fi + Cellular) | iOS reconnects the tunnel itself after drops and reboots |

Verified 2026-12-02: console and app settings matched the table. After
VPN On Demand was turned on, opening a `*.kaermorhen.fyi` URL brought the
tunnel up automatically.

Checking it (phone on LTE, Wi-Fi off):

- `https://<app>.kaermorhen.fyi` loads → split DNS + subnet route work.
- An ad-heavy site still shows ads → general browsing doesn't go through
  the Pi-holes.
- Pi-hole Query Log, filtered to `tailscale-1` (`.203`, SNAT, see design
  notes): only `kaermorhen.*` lookups appear from the phone.

Notes:

- **One VPN at a time on iOS.** The phone also has Proton VPN for occasional
  private browsing. Connecting Proton disconnects Tailscale (and the other
  way round), so lab URLs fail while Proton is up. With On Demand on,
  Tailscale may take the tunnel back from Proton; not yet tested. If it
  does, turn VPN On Demand off for the Proton session and back on after.
  Don't enable Proton's always-on / kill switch, which would block the
  handover back.
- **Both at once, if ever wanted**: Tailscale's paid Mullvad add-on (about
  $5/month for 5 devices) adds Mullvad servers as exit nodes inside the
  tailnet. Browsing goes through Mullvad while lab names and the subnet
  route keep working, all in one VPN. Not adopted: Proton use is too
  rare to justify it.
- **Visited Wi-Fi on the same `/24` as home** breaks remote access: the
  local route beats the subnet route, and the Pi-hole nameservers sit
  inside the clashing range. Use LTE instead. Captive portals on such a
  network may also need Tailscale off briefly to log in. Full write-up
  (2026-11-09 incident, diagnosis, fix):
  [Gotchas](#gotchas-hit-and-the-fixes).
- **Lab names depend on the Pi-holes.** If both are down, `*.kaermorhen.fyi`
  fails remotely, but general browsing is unaffected (see the split DNS
  failure domain in the design notes).

## Next steps (not yet built)

- ~~Failover acceptance test~~ **done — see "Failover test" section.**
- **Optional — exit node** (`--advertise-exit-node`): full-tunnel browsing
  through home (Pi-hole ad-blocking everywhere). Off by default; decide when
  there's a use case.
- **Reverse proxy interplay** — **done (built 2026-08-12,
  [proposal 003](proposals/003-reverse-proxy.md))**. Remote clients get clean
  `https://<app>.kaermorhen.fyi` URLs via this route, with one correction to
  the assumption above: real certs rule out `.internal` (no public CA will sign
  it), so the names landed on a registered domain instead. That meant **one**
  tailnet change rather than none — `kaermorhen.fyi` added to the split-DNS
  list alongside `kaermorhen.internal`, pointing at both Pi-holes. Verified
  2026-08-21 via `tailscale dns status` on tailscale-1.
