# Network plan

Address plan and VMID convention for the home network (single flat /24 for now),
adopted 2026-07-10. Covers the whole network, not just Proxmox.

The subnet prefix is a placeholder per `CLAUDE.md`: `<LAN_PREFIX>` (e.g. the
`192.168.x` part), resolved in the git-ignored `secrets.local.yaml`. Addresses
below are written as last octets (`.NN` = `<LAN_PREFIX>.NN`).

## Core rule: VMID = last octet

Every Proxmox guest's VMID equals the last octet of its IP (`.150` ↔ VMID 150).
This works cleanly because Proxmox **does not allow VMIDs below 100**, which
naturally splits the /24: everything below .100 is physical/human space,
everything from .100 up is guest space.

Consequences:

- A guest's IP is derivable from its VMID (and vice versa) — nothing to look up.
- Guests get **static IPs in their own config** (`--net0 ip=...`), never DHCP —
  a guest's identity must not depend on the router being alive.
- The router's DHCP pool must be bounded to `.31–.99` so it can never wander
  into guest space.

## Address map

| Range | Purpose |
|---|---|
| .1 | Router / gateway |
| .2–.19 | Reserved — future network gear (APs, second switch) |
| .20–.30 | Infra tier: switch and Proxmox nodes |
| .31–.99 | DHCP pool — all normal home devices (phones, laptops, TV, printer, IoT until VLANs); router-side reservations for devices needing stable IPs |
| .100–.199 | geralt guests (VMID = octet) |
| .200–.254 | yennefer guests (VMID = octet) |
| .255 | Broadcast — unusable (hence yennefer's band ends at .254) |

The guest-space asymmetry (geralt 100 slots, yennefer 55) matches the hardware
asymmetry — the workhorse gets the bigger namespace.

### Second subnet: the storage network (`<STORAGE_PREFIX>.0/24`, 2026-08-23)

A **second, private /24** carries NFS traffic between geralt and ciri and nothing
else. It is not part of the map above and never touches the LAN.

| Address | Host |
|---|---|
| `<STORAGE_PREFIX>.21` | geralt, on `vmbr1` |
| `<STORAGE_PREFIX>.150` | ciri (VM 150), `net1` → `eth1` |

**Same last-octet convention as the LAN**, deliberately — an address is readable
on either network without a lookup.

- `vmbr1` on geralt has **`bridge-ports none`**: a bridge with *no physical
  port*. There is no path from the LAN to `<STORAGE_PREFIX>.21` — isolation by
  topology, not by an export allowlist or a firewall rule that can drift. Host↔
  guest traffic runs at virtio/memory speed (measured 0.195 ms RTT) and never
  touches the `alx` NIC, which already logs chronic AER noise.
- The prefix had to come from **`10.0.0.0/8`**: ciri's docker bridges already
  occupy `172.17.0.0/16`–`172.26.0.0/16` and docker allocates further networks
  out of `172.16.0.0/12` on demand. `10.2.0.0/24` was also avoided (gluetun's
  WireGuard address — an isolated netns, but not worth the ambiguity).
- Real value in `secrets.local.yaml` as `STORAGE_PREFIX`; see
  [proposal 005](proposals/005-nfs-media-share.md).

### Infra tier assignments (.20–.30)

| Octet | Device |
|---|---|
| .20 | TP-Link TL-SG108E switch |
| .21 | geralt (Proxmox node, `vmbr0`; also `<STORAGE_PREFIX>.21` on the port-less `vmbr1` — see below) |
| .22 | yennefer (Proxmox node, `vmbr0`) |
| .23–.29 | Future nodes / corosync QDevice |
| .30 | Spare |

## Guest function bands

Loose bands — the goal is telling what something is from its ID, not rigid law.

### geralt (1xx)

| Band | Purpose | Planned/assigned |
|---|---|---|
| 100–109 | Core infra LXCs | **101 Pi-hole #1 (built 2026-07-11)** · **103 Tailscale standby `tailscale-2` (built 2026-07-13 — warm standby mirroring 203; [tailscale.md](tailscale.md))** · **104 Uptime-Kuma (built 2026-07-11 as 103, renumbered 2026-07-13 to mirror Beszel 204 — the right side to watch yennefer/hub from; [uptime-kuma.md](uptime-kuma.md))** · **102 reverse proxy `proxy` (Caddy — moved here from 202 on 2026-11-17 so a yennefer outage no longer takes the names down; [proposal 015](proposals/015-proxy-move-to-geralt.md), [README](../configs/geralt/proxy/README.md))** (102 previously held the Beszel hub for one day, 2026-07-10, before it moved to 204) |
| 110–149 | Service LXCs | — |
| 150 | Docker VM (all compose apps) | **150 ciri (built 2026-07-11 — Ubuntu 26.04, Docker; [docker-vm.md](docker-vm.md))** |
| 151–189 | Future VMs (AI/GPU workloads, OPNsense if VLANs) | — |
| 190–199 | Scratch / test guests | 199 restore-test (throwaway) |

### yennefer (2xx)

| Band | Purpose | Planned/assigned |
|---|---|---|
| 200–209 | Infra LXCs | **200 PBS (built 2026-07-10; [backups.md](backups.md))** · **201 Pi-hole #2 (built 2026-07-11)** · ~~202 reverse proxy~~ (built 2026-08-12 per [proposal 003](proposals/003-reverse-proxy.md); **moved to geralt 102 on 2026-11-17**; stopped, destroy pending. The slot is then free) · **203 Tailscale subnet router `tailscale-1` (built 2026-07-13 — whole-LAN remote access + split DNS; [tailscale.md](tailscale.md))** · **204 Beszel hub (moved from geralt 2026-07-10 — a hub can't alert its own host's death, so it watches the busy node from the stable one)** · **205 Pulse `pulse` (built 2026-09-07 — per-guest Proxmox/PBS view feeding the lab dashboard; polls geralt, yennefer and PBS as three separate instances with read-only tokens and pinned certificate fingerprints, because the nodes are standalone; [proposal 008](proposals/008-lab-dashboard.md))** |
| 210–219 | VMs | 210 HAOS (Home Assistant OS; `marlene` when built) |
| 220–249 | Service LXCs / future | — |
| 250–254 | Scratch / test | — |

Keep these tables current — they are the allocation registry. Claim an ID here
when a guest is created.

**Guest naming** (settled 2026-07-13, after a same-day full-lore experiment
was rolled back): **LXCs get functional names** (`pihole-1`, `uptime-kuma`,
`beszel`, `pbs`, `tailscale-1`/`-2`) — with a growing fleet of
single-purpose containers, name-recall beats theme. **Lore names belong to
VMs and PVE nodes only**: the few big, long-lived guests (`ciri` = docker
VM 150, riding on her guardian `geralt`; a future HAOS VM can be
`marlene`). Kept from the experiment: the **mirror-pair rule** — paired
services share their last two digits across nodes (101/201 Pi-holes,
103/203 Tailscale, 104/204 watchers).

## Design notes

- **DNS**: Pi-holes at `.101` and `.201` (x01 = "first service on node x") —
  router's DHCP DNS points at both, one per node so a single node reboot never
  takes the house's DNS down. Built 2026-07-11; as-built runbook in
  [dns.md](dns.md). Note: both handout entries are Pi-holes, never a public
  resolver as "secondary" — clients race the two rather than failing over, so a
  public secondary breaks blocking and causes intermittent hangs.
- **Cluster status**: nodes run standalone (no corosync cluster) until a third
  vote exists — a 2-node cluster freezes management on the survivor whenever
  either node is down. The VMID bands keep a future cluster merge collision-free.
- **Storage traffic is already off the LAN** — the `vmbr1` split above is a
  working precedent for the VLAN plan below: a second subnet with its own shape,
  reachable only where it should be. It needed no switch support because it never
  leaves the host.
- **VLANs (future)**: when IoT segmentation happens, each VLAN becomes its own
  /24 with the same internal shape (router .1, infra low, DHCP middle, static
  high); this map remains the management/services network unchanged. `vmbr0` on
  both nodes can be made VLAN-aware ahead of time at zero cost.
- **Switch caveat** (TL-SG108E): its management UI answers on any VLAN — it
  cannot tag its own management traffic — so VLAN isolation is soft where the
  switch itself is concerned.

## Next steps

1. **Renumber the LAN to an uncommon prefix (next networking item, raised
   2026-11-09).** Today's `<LAN_PREFIX>` is a common consumer router
   default. Any remote network that uses the same `/24` makes Tailscale
   remote access fail completely: the local route beats the subnet route,
   so both IPs and split DNS fail (incident and workarounds in
   [tailscale.md → Gotchas](tailscale.md#gotchas-hit-and-the-fixes)).
   - **Target**: a `/24` picked at random inside `10.0.0.0/8` (avoid
     `10.0.0.x`/`10.0.1.x`, `192.168.0–2.x`, Docker's `172.17–31.x`,
     iPhone hotspot `172.20.10.x`, and Tailscale's own `100.64/10`). Record
     it in `secrets.local.yaml`, so the `<LAN_PREFIX>` placeholder stays
     stable and the docs need no rewrite. The last-octet plan above
     carries over unchanged. Only the prefix moves.
   - **Unaffected**: the storage network `<STORAGE_PREFIX>` (host-internal
     bridge).
   - **Touch list (draft, verify by grep on the day)**: router LAN IP +
     DHCP pool `.31–.99` + DHCP DNS handout (browser-only, see router
     access notes); `vmbr0` address + gateway on both nodes, plus each
     node's `/etc/hosts` entry; every guest's static `--net0 ip=/gw=`
     (LXCs via `pct set`, ciri via cloud-init/netplan); Pi-hole local DNS
     records (pihole-1, then nebula-sync); conditional forwarding target;
     NFS export ACLs; both Tailscale routers' `--advertise-routes`, route
     re-approval, and the split-DNS nameservers in the admin console;
     Uptime-Kuma and Beszel targets that use IPs; router-side DHCP
     reservations; local `~/.ssh/config` `lab-*` entries.
   - **Order matters**: both nodes are reached over this LAN, so a
     half-done renumber locks you out remotely. Do it on-site, one node at
     a time, with a console (keyboard + screen) ready.
