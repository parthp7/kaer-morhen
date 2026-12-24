# Monitoring & alerting setup

Monitoring stack for cluster **kaermorhen**, built 2026-07-10.
Design rationale (Beszel vs Grafana/Netdata debate): [Proposal 001 §2](proposals/001-initial-infrastructure-plan.md).
IDs/IPs follow the [network plan](network.md); storage referenced: [storage.md](storage.md).

Two layers, one phone notification channel:

1. **Beszel** — metrics dashboard + threshold alerts (CPU, memory, disk, net,
   temperature, host-down, SMART view, Docker stats later).
2. **Native failure alerting** — the services that *own* each failure report it
   directly: PVE's notification system (backup job failures), `zed` (ZFS pool
   faults), `smartd` (disk pre-failure). A metrics dashboard is the wrong owner
   for these; the natives were already installed and only needed wiring.

Everything delivers to a single **ntfy.sh topic** subscribed on the phone.

## Architecture

| Piece | Where | Detail |
|---|---|---|
| Beszel hub | LXC **204** on yennefer (`.204`) | Debian 13, unprivileged, nesting=1, 1 core / 512 MiB, UI `http://<LAN_PREFIX>.204:8090`; built as 102 on geralt, relocated same day (step 6) |
| Beszel agent | both PVE hosts, bare metal | `beszel-agent.service`, binary install, ~15 MiB RAM |
| Alert delivery | **ntfy.sh** public server, secret topic | topic in `secrets.local.yaml` (`NTFY_TOPIC`) and `/etc/ntfy.topic` on each node |
| PVE notifications | webhook target `ntfy`, both nodes | fires on vzdump failures etc. via `default-matcher` |
| zed → ntfy | geralt | native OpenZFS 2.2+ support; pool faults, checksum errors, scrub results |
| smartd → ntfy | both nodes | `-M exec` handler [`scripts/monitoring/smartd-ntfy.sh`](../scripts/monitoring/smartd-ntfy.sh) |
| ZFS scrub | geralt, stock PVE cron | `/etc/cron.d/zfsutils-linux`: scrub 2nd Sunday, TRIM 1st Sunday monthly |

**Why public ntfy.sh, not self-hosted**: alert delivery must live *outside* the
lab's failure domain — a self-hosted ntfy on a dead node delivers nothing. The
topic name is the only credential (anyone who knows it can read/post), so it is
random and treated as a secret.

**Hub placement (revised 2026-07-10)**: the hub was built as LXC 102 on geralt
and moved to yennefer the same day (step 6). A hub cannot alert its own host's
death, so the watcher belongs on the stable ground: geralt is the loaded,
tinkered-with node whose sudden death most wants a phone ping — now covered
within ~1 min. The residual blind spot is a total *yennefer* failure; it is
partially covered indirectly (geralt's nightly job can't reach PBS → PVE
notification from geralt → ntfy) and fully closable later with an external
dead-man heartbeat (healthchecks.io-style) or Uptime-Kuma on geralt.

## Build runbook

All commands as **root** on the node indicated. As-executed 2026-07-10,
including corrections discovered along the way (called out inline).

### 0. ntfy topic

```bash
# generate once, anywhere
echo "kaermorhen-$(openssl rand -hex 6)"
```

- Record as `NTFY_TOPIC` in `secrets.local.yaml`; it is `<NTFY_TOPIC>` in all
  tracked files.
- Subscribe to the topic in the ntfy phone app.
- Test delivery first: `curl -d "hello" https://ntfy.sh/<NTFY_TOPIC>`

```bash
# BOTH nodes — local copy for services (smartd handler reads this)
echo "<NTFY_TOPIC>" > /etc/ntfy.topic && chmod 600 /etc/ntfy.topic
```

### 1. Beszel hub — LXC 102 (geralt) — *since relocated to 204, see step 6*

```bash
pct create 102 local:vztmpl/debian-13-standard_13.1-1_amd64.tar.zst \
  --hostname beszel --unprivileged 1 --features nesting=1 \
  --cores 1 --memory 512 --swap 256 \
  --rootfs silver-guests:4 \
  --net0 name=eth0,bridge=vmbr0,ip=<LAN_PREFIX>.102/24,gw=<LAN_PREFIX>.1 \
  --onboot 1 --start 1

pct exec 102 -- bash -c 'apt update && apt install -y curl'
pct exec 102 -- bash -c 'curl -sL https://get.beszel.dev/hub -o /tmp/install-hub.sh \
  && chmod +x /tmp/install-hub.sh && /tmp/install-hub.sh'
pct exec 102 -- systemctl status beszel-hub --no-pager
```

- **The hub's unit is `beszel-hub.service`** — not `beszel` (as some docs
  suggest) and not `beszel-agent` (that's the host agent's unit).
- No `--auto-update`: the alerting stack updates when we choose (re-run the
  install script).
- Nightly 04:00 `--all 1` backup job covers CT 102 automatically from day one.

Browser → `http://<LAN_PREFIX>.102:8090` → create the admin account (recorded
in `secrets.local.yaml` as `BESZEL_ADMIN_USER` / `BESZEL_ADMIN_PASSWORD`).

### 2. Agents on both PVE hosts (bare metal)

The agent runs directly on each node — that is what sees host temperatures,
ZFS mountpoints, and SMART. In the hub UI, **Add System** (name `geralt`, host
`<LAN_PREFIX>.21`; then `yennefer`, `.22`) — the dialog generates the exact
install command with that hub's key/token:

```bash
# on the node, from the Add System dialog
curl -sL https://get.beszel.dev -o /tmp/install-agent.sh && chmod +x /tmp/install-agent.sh \
  && /tmp/install-agent.sh -k "<BESZEL_PUBKEY>" -t "<BESZEL_TOKEN>"
```

Default connection mode: hub polls agent on port 45876 — fine on the flat LAN.

Teach each agent about the non-root filesystems (default is `/` only), and
give each one a readable label with the `__` separator (agent ≥ 0.13.2 —
see step 7):

```bash
systemctl edit beszel-agent   # writes .service.d/override.conf
# geralt:    [Service]  Environment="EXTRA_FILESYSTEMS=/silver__silver-zfs,/steel__steel-zfs,/mnt/media__movies-a,/meteorite/photos__photos-a"
# yennefer:  [Service]  Environment="EXTRA_FILESYSTEMS=/mnt/backup__pbs-backup,/mnt/media-b__tv-b,/mnt/archive__archive-b"
# (proposal 019, 2026-12-11: the 4 TB drives A/B replaced the Seagate's /mnt/media__media-usb)
systemctl restart beszel-agent
```

Labels shown here are the current (2026-09-02) values; the original build set
bare paths and no labels. ciri's agent carries its own list — see
[docker-vm.md](docker-vm.md).

Temperatures (coretemp) and the SMART tab appeared without extra packages.
PVE ships smartmontools, and no lm-sensors is needed on this hardware.

**geralt: the Kingston's "Sensor 2" is hidden (2026-12-25).** The SNVSE500G
(`silver`) reports a flat ~72 °C on its second sensor whatever the load. The value
comes from the drive's firmware, so it can't be fixed on the host. Beszel's
headline temperature is the hottest sensor, so geralt never showed below ~73 °C.
A separate drop-in filters it out:

```bash
cat > /etc/systemd/system/beszel-agent.service.d/sensors.conf <<'EOF'
[Service]
Environment="SENSORS=-nvme_sensor_2"
EOF
systemctl daemon-reload && systemctl restart beszel-agent
```

- The leading `-` makes the list a blacklist; without it, `SENSORS` is a whitelist
  and every other sensor disappears.
- Verified in the hub's data: `nvme_sensor_2` stopped, the other 11 sensors kept
  reporting, and the headline dropped from ~73 °C to 63 °C. The headline is still
  the hottest sensor, which is now usually the PCH rather than the CPU.
- To undo it, delete the drop-in, then `daemon-reload` and restart the agent.
- The drive's NVMe error-log count is high (~474,000 on 2026-12-25). The entries
  checked were all `Invalid Field in Command`, probably from monitoring reading
  min/max limits the drive doesn't support. The filter runs after the read, so it
  won't stop the count. Watch media errors (0) instead.

**SMART data needs capabilities (fixed 2026-11-17).** The SMART tab was empty on
both nodes for a long time. The agent runs as the unprivileged `beszel` user, and
membership of the `disk` group only lets it open the drives. Reading SMART needs
kernel capabilities on top of that:
- **SATA:** ATA pass-through needs `CAP_SYS_RAWIO`. Without it, the agent logs
  `smartctl failed … no serial number (exit status 2)`.
- **NVMe:** admin commands need `CAP_SYS_ADMIN`. The NVMe device files also have to
  be readable by the `disk` group, because the default is `root`-only `0600`.

The capability is set in a separate drop-in, so agent updates and `override.conf`
don't touch it:

```bash
# both nodes — /etc/systemd/system/beszel-agent.service.d/smart.conf
[Service]
AmbientCapabilities=CAP_SYS_RAWIO CAP_SYS_ADMIN      # yennefer: CAP_SYS_RAWIO only (no NVMe)
CapabilityBoundingSet=CAP_SYS_RAWIO CAP_SYS_ADMIN

# geralt only — /etc/udev/rules.d/60-nvme-disk-group.rules
SUBSYSTEM=="nvme", KERNEL=="nvme[0-9]*", GROUP="disk", MODE="0660"
```

Apply with `udevadm control --reload && udevadm trigger --subsystem-match=nvme`, then
`systemctl daemon-reload && systemctl restart beszel-agent`. Trade-off: `CAP_SYS_ADMIN`
is close to root, on an agent that listens on :45876. It was accepted on geralt
because the drives are old and their wear data is wanted in Beszel.

Check it read-only:
- `grep CapEff /proc/$(systemctl show -p MainPID --value beszel-agent)/status`;
- the hub's `smart_devices` table should hold 4 rows for geralt and 2 for yennefer.

**After a node reinstall, the agent's fingerprint changes.** The agent keeps it in
`/var/lib/beszel-agent/fingerprint`, which isn't in the host tarball. The hub then
rejects the WebSocket with `fingerprint mismatch`, and the agent falls back to SSH
mode on :45876. Data still flows, but the log fills with warnings.

Fix (done for yennefer 2026-11-17):
1. Beszel → Settings → Tokens & Fingerprints → the node → reset.
2. **The reset also issues a new token**, so the agent then gets `401` until it's
   updated. Copy the new token and set it in the agent:
   `sed -i 's/^Environment="TOKEN=.*"$/Environment="TOKEN=<new>"/' /etc/systemd/system/beszel-agent.service`
3. Run `systemctl daemon-reload && systemctl restart beszel-agent`. A restart is
   needed in any case: while the SSH fallback is connected, the agent doesn't retry
   the WebSocket.

Done when the log shows `WebSocket connected` and there is an ESTAB connection to the hub on :8090.

### 3. Beszel alerts → ntfy

Hub UI → **Settings → Notifications** → add URL (Shoutrrr schema), then Test:

```
ntfy://ntfy.sh/<NTFY_TOPIC>
```

Per-system alert thresholds (bell icon on each system):

| Alert | geralt | yennefer | Rationale |
|---|---|---|---|
| Status (down) | on | on | host-down within ~1 min |
| Temperature | 85 °C / 10 min | 85 °C / 10 min | threshold is global per host → set for the CPU; disk temps are smartd's job |
| Disk usage | 80 % / 30 min | 80 % / 30 min | matches the ZFS ~80 % watchline (storage.md) |
| CPU | 90 % / 20 min | 90 % / 20 min | long window — transcodes/OCR legitimately spike |
| Memory | 90 % / 10 min | 85 % / 10 min | yennefer tighter: 8 GB has no slack |

Beszel alerts are **static thresholds**, not anomaly detection — accepted
trade-off (Proposal 001 §2 debate). The real "sudden failure" cases are owned
by step 4.

### 4. Native failure alerts → same topic

#### 4a. PVE notification system (BOTH nodes — standalone, nothing syncs)

UI path (the config file wants base64-encoded templates — UI is the sane way):
Datacenter → Notifications → **Add → Webhook**:

- Name `ntfy`, URL `https://ntfy.sh/<NTFY_TOPIC>`, Method POST
- Header `Title` = `{{ title }}`, Body `{{ message }}`
- **Test** button → phone.

Then edit `default-matcher` to also target `ntfy` (kept `mail-to-root` too —
harmless, goes nowhere). Covers vzdump job failures, replication, fencing,
package-update notices.

#### 4b. zed → ntfy (geralt — ZFS pool faults)

Native in OpenZFS ≥ 2.2. **The file is `/etc/zfs/zed.d/zed.rc`** (not
`/etc/zfs/zed.rc` as commonly written):

```bash
# /etc/zfs/zed.d/zed.rc — uncomment/set:
#   ZED_NTFY_TOPIC="<NTFY_TOPIC>"
# ZED_NTFY_URL left unset — zed defaults it to https://ntfy.sh
systemctl restart zfs-zed
```

Fires on pool degradation, I/O and checksum errors, and scrub completions.
Scrubs themselves are already scheduled by stock PVE
(`/etc/cron.d/zfsutils-linux`, 2nd Sunday monthly) — so silent bit-rot gets
surfaced at least monthly.

#### 4c. smartd → ntfy (BOTH nodes — disk pre-failure)

Handler script lives in the repo: [`scripts/monitoring/smartd-ntfy.sh`](../scripts/monitoring/smartd-ntfy.sh).

```bash
install -m 0755 smartd-ntfy.sh /usr/local/bin/smartd-ntfy.sh

# /etc/smartd.conf — replace the default DEVICESCAN line with:
#   DEVICESCAN -a -n standby,q -m <nomailer> -M exec /usr/local/bin/smartd-ntfy.sh
#
# geralt AND yennefer — one extra line above it for each node's 4 TB USB
# drive (proposal 019; replaced the Seagate line 2026-12-11). DEVICESCAN may
# enumerate a USB enclosure as SCSI and never try `-d sat`, so name it
# explicitly, by-id (the kernel name changes across a bus drop). Temperature
# alerts at 45/50 °C, short test daily 03:00, long test monthly on the 1st:
#   /dev/disk/by-id/ata-WDC_WD40EFZZ-68CPAN0_<GERALT_HDD4T_SERIAL> -d sat -a -n standby,q -W 4,45,50 -s (S/../.././03|L/../01/./04) -m <nomailer> -M exec /usr/local/bin/smartd-ntfy.sh
#   (yennefer: same with <YENNEFER_HDD4T_SERIAL>)
systemctl restart smartmontools

# full-chain test: temporarily append " -M test" to that line, restart,
# confirm on phone, revert.
```

- `-a` — health status, failing/prefail attributes, reallocated + pending
  sectors, self-test and ATA error log growth.
- `-n standby,q` — don't spin up sleeping HDDs just to poll them.
- `-m <nomailer>` is literal — required boilerplate when using `-M exec`.
- Limit: attribute 199 (UDMA CRC — geralt's HDD sits at 37) is *not* alerted
  on growth by default; it is visible in Beszel's SMART tab — check when
  curious (the storage.md watchline).

### 5. Verification (read-only)

```bash
# geralt
pct status 102
pct exec 102 -- systemctl is-active beszel-hub
curl -s -o /dev/null -w '%{http_code}\n' http://<LAN_PREFIX>.102:8090   # 200
systemctl is-active beszel-agent zfs-zed smartmontools
systemctl show beszel-agent -p Environment   # not `systemctl cat | grep` — see gotchas
grep -E '^ZED_NTFY' /etc/zfs/zed.d/zed.rc
grep -vE '^\s*#|^\s*$' /etc/smartd.conf   # TWO lines: the USB disk, then DEVICESCAN
cat /etc/cron.d/zfsutils-linux            # TRIM 1st Sunday, scrub 2nd Sunday
cat /etc/pve/notifications.cfg           # webhook 'ntfy' + default-matcher

# yennefer (same minus zed/zfs lines)
systemctl is-active beszel-agent smartmontools
systemctl show beszel-agent -p Environment
grep -vE '^\s*#|^\s*$' /etc/smartd.conf   # ONE line: DEVICESCAN (no USB disk here)
cat /etc/pve/notifications.cfg
```

Verified 2026-07-10: hub running (`beszel-hub.service`, UI 200), agents active
on both hosts with correct `EXTRA_FILESYSTEMS`, zed topic set, smartd handlers
in place (`/etc/ntfy.topic` mode 600 on both), PVE webhook target + matcher on
both nodes, scrub cron present. ntfy delivery confirmed on phone at every
stage (Beszel test, PVE test button, smartd `-M test`).

### 6. Hub relocation: 102 (geralt) → 204 (yennefer), 2026-07-10

Reasoning: hub load is negligible either way (~50–100 MiB, KB/s traffic) — the
move is purely about failure domain (see "Hub placement" above). Done as a
PBS backup-restore: history, alert thresholds, and ntfy config all live in the
hub's data directory and travel with the container. Agents need no changes —
the hub dials them, not the reverse. 204 sits in yennefer's 200–209 infra band
next to PBS; 201 stays reserved for Pi-hole #2 (the `.101`/`.201` symmetry).

```bash
# geralt — final consistent image
pct stop 102
vzdump 102 --storage pbs-vault --mode stop --notes-template '{{guestname}}'

# yennefer — restore under the new VMID (the one operation that can change it)
pvesm list pbs-vault | grep ct/102          # newest volid
pct restore 204 pbs-vault:backup/ct/102/<timestamp> --storage local-lvm
pct set 204 --net0 name=eth0,bridge=vmbr0,ip=<LAN_PREFIX>.204/24,gw=<LAN_PREFIX>.1
pct start 204                               # omit hwaddr above -> fresh MAC

# verify BEFORE destroying: UI on .204 with history intact, both systems
# reporting, notification test to phone, beszel-hub active

# geralt — retire the original (destructive)
pct destroy 102 --purge

# PBS — forget the orphaned ct/102 group (prune keeps most-recent per group
# forever otherwise — the CT 199 lesson)
pvesm free pbs-vault:backup/ct/102/<timestamp>   # per snapshot
```

Backup coverage flipped automatically (`--all 1`): 204 was picked up by
yennefer's very next 04:30 run. Verified post-move: 204 running with correct
config and fresh MAC, hub UI 200 on `.204`, both agents reporting, geralt
guest-free, datastore holding only `ct/200` and `ct/204` groups.

### 7. Extra filesystems: coverage audit + labels (2026-09-02)

Agents show **`/` only** unless told otherwise, so every disk added after the
original build was silently invisible on the hub. Audited all three agents
(all on binary `beszel-agent` 0.18.7) and closed the gaps:

| Host | Was monitored | Added | Final `EXTRA_FILESYSTEMS` |
|---|---|---|---|
| geralt | `/`, `/silver`, `/steel` | **`/mnt/media`** (sdm1, 916 G SMR USB) | `/silver__silver-zfs,/steel__steel-zfs,/mnt/media__media-usb` → since 019: `…,/mnt/media__movies-a,/meteorite/photos__photos-a` |
| yennefer | `/`, `/mnt/backup` | — (already complete) | `/mnt/backup__pbs-backup` → since 019: `…,/mnt/media-b__tv-b,/mnt/archive__archive-b` |
| ciri | `/`, `/data` | **`/mnt/ai-models`**, **`/mnt/torrents`**, **`/mnt/photos`** | `/data__docker-data,/mnt/ai-models__ai-models,/mnt/torrents__torrents,/mnt/photos__photos` |

The material gap was geralt's `/mnt/media` — the least trustworthy device in
the lab ([storage.md](storage.md) SMR watchline) had no usage panel and no
80 % alert for ~7 weeks.

**Naming**: there is no rename field in the hub UI
([issue 1472](https://github.com/henrygd/beszel/issues/1472) is open). The
agent-side mechanism is a **double underscore** between device/mount and
label — `/mnt/media__media-usb` — supported since agent 0.13.2. Commas are the
list separator, so labels can't contain them; keep spaces out too. Beszel keys
per-filesystem history by the displayed name, so a rename starts a fresh series
and the old name's history stays behind — pick names once and don't churn them.

**ciri deliberately omits `/mnt/media`** (the NFS mount from geralt): it is the
same physical disk as geralt's `/mnt/media`, so including it would duplicate
the panel and fire the 80 % disk alert twice for one event. Monitored at the
source. Mount liveness is covered by Uptime-Kuma and
[`media-mount-health.sh`](../scripts/monitoring/media-mount-health.sh) instead.
ciri also sets `DISK_USAGE_CACHE=5m` — `statfs` on a stalled network mount can
block the collector; cheap insurance given `/mnt/photos` is virtiofs and NFS
may be added later.

```bash
# applied on all three via the existing .service.d/override.conf
systemctl daemon-reload && systemctl restart beszel-agent
systemctl show beszel-agent -p Environment     # effective value, drop-ins merged
```

Verified 2026-09-02: all three agents `active`, panels up on the hub with the
labels above.

### 8. Storage monitors after proposal 019 (2026-12-11)

The 4 TB drives replaced the Seagate, so the media monitors were re-pointed and
extended. Every Kuma monitor below is a **push** monitor; scripts live in
[scripts/monitoring/](../scripts/monitoring/README.md) and
[scripts/proxmox/](../scripts/proxmox/README.md).

| Kuma monitor | Host | Unit | What it proves |
|---|---|---|---|
| media export (existing) | geralt | `media-export-health.timer` (30 s) | `/mnt/media` is **zfs** `meteorite/media`, readable, exported |
| Drive A link | geralt | `media-link-health.timer` (5 min) | `MEDIA_LABEL=meteorite`: 5000M link, `max_sectors_kb` ≥ 512, 0 USB drops / 24 h |
| Drive B link | yennefer | `media-link-health.timer` | same for `MEDIA_LABEL=media-b` |
| Drive B export | yennefer | `media-export-health.timer` | `/mnt/media-b` ext4, readable, exported, nfsd on yennefer's LAN IP |
| media mount (existing) | ciri | `media-mount-health.timer` | ciri reads real bytes from `/mnt/media` |
| ciri media-b / manga / books | ciri | `media-mount-health@{media-b,manga,books}.timer` (5 min) | ciri reads real bytes from each share |

Auto-repair (ntfy on every action, no Kuma monitor of their own — the link
monitors count the drops they hide): `meteorite-autoclear.service` on geralt
(`zpool clear` / `import` when drive A returns), `media-autoheal.service` on
yennefer (remount + re-export drive B). `smartd` watches both drives
explicitly; Beszel shows usage for `movies-a`, `photos-a`, `tv-b`, `archive-b`.

## Gotchas recap

- Hub systemd unit is **`beszel-hub.service`**; host agents are
  `beszel-agent.service`.
- zed config path is **`/etc/zfs/zed.d/zed.rc`**.
- Beszel's temperature alert threshold is global per host (one value for all
  sensors) — set it for the CPU; disks are smartd's job.
- PVE notification config is per node — standalone nodes need it done twice.
- `-m <nomailer>` must accompany smartd's `-M exec`.
- Agents only watch `/` by default — `EXTRA_FILESYSTEMS` for everything else,
  and nothing warns you when a newly mounted disk goes unmonitored. Re-audit
  after every disk add (step 7).
- **Read the agent's env with `systemctl show beszel-agent -p Environment`, not
  `systemctl cat beszel-agent | grep EXTRA_FILESYSTEMS`.** All three agents
  have a `.service.d/override.conf`; grepping `cat` for one variable hides the
  drop-in's other contents and invites the wrong conclusion about where a
  setting lives. `show` prints the merged, effective value.
- Extra-filesystem labels come from the agent (`path__label`), not the hub —
  there is no rename in the UI, and renaming starts a fresh history series.
- **The step 6 hub relocation did not update the agents' `HUB_URL`.** Both PVE
  agents kept pointing at the retired hub LXC `.102` (found 2026-09-02); ciri,
  built after the move, correctly says `.204`. Inert under the default
  hub-polls-agent mode on 45876 — which is how all three report — but it would
  break them if the connection is ever flipped to the agent-dials-hub
  WebSocket mode. Override it in the drop-in rather than the installer-owned
  unit file:

  ```ini
  # /etc/systemd/system/beszel-agent.service.d/override.conf
  [Service]
  Environment="HUB_URL=http://<LAN_PREFIX>.204:8090"
  ```

  `HUB_URL` is independent of the `KEY`/`TOKEN` registration pair, so this
  corrects an address without re-registering the system or losing history.
  **Corrected on both PVE agents 2026-09-02**; all three now read `.204`.
  Note the scheme: the hub serves **plain HTTP, no TLS listener** — a
  `https://` HUB_URL fails with curl exit 35, and does so silently, because
  nothing dials it under the default polling mode.

## Tool scope — Beszel vs Pulse (evaluated 2026-09-12)

Question raised once Pulse had been running a few days
([proposal 008](proposals/008-lab-dashboard.md), LXC 205, built 2026-09-07):
should Beszel be retired in favour of Pulse, or should temperature tracking move
to Pulse?

**Decision: keep both, split unchanged.** They are complementary. The only real
duplication is node CPU/memory, which both happen to display.

### The premise that does not hold

*"Both need agents on every LXC/VM for the rich data."* Not true:

- **Pulse is agentless.** It polls the PVE and PBS APIs — which is exactly why it
  needed read-only tokens and pinned certificate fingerprints instead of anything
  installed in a guest.
- **Beszel needs one agent per system**, and they are already running on
  **geralt, yennefer and ciri**.
- **For temperature specifically Pulse needs a host-side component anyway**:
  `pulse-host-agent` natively on the host, or `pulse-sensor-proxy` on each PVE
  node because Pulse lives in an LXC. Both tools then read the same
  `/sys/class/hwmon` files Beszel's agents already read. **The tool is not the
  bottleneck for temperature — see [proposal 011 brief](proposals/011-temperature-monitoring.prompt.md).**

### Capability split

| Capability | Beszel | Pulse |
|---|---|---|
| Host CPU / memory / disk / net | ✅ agent | ✅ API |
| Host + NVMe temperatures | ✅ already working | ⚠️ needs a sensor proxy per host |
| **Docker containers (35 on ciri)** | ✅ | ❌ structurally impossible |
| **GPU telemetry (card is inside ciri)** | ✅ via ciri's agent | ❌ structurally impossible |
| Inside-guest filesystems | ✅ `EXTRA_FILESYSTEMS` | ❌ |
| Alerting → ntfy | ✅ wired, thresholds tuned | ⚠️ deliberately **off** (proposal 008) |
| Non-Proxmox targets | ✅ | ❌ |
| PBS datastores / backup jobs | ❌ | ✅ |
| Per-guest view with no agent installed | ❌ | ✅ |

### Why retiring Beszel would be a net loss

Pulse reads the Proxmox API, so **ciri is a single guest row to it** — it cannot
see the 35 containers, their per-container CPU/memory, or ciri's internal
filesystems. The GTX 1060 is VFIO-bound to ciri, so **GPU metrics are only ever
reachable from inside ciri**, where Pulse can never reach. Retiring Beszel would
additionally mean rebuilding the entire ntfy alert chain (host-down, temperature,
disk, CPU, memory thresholds) inside a tool whose alerting was disabled on
purpose.

Against that, retirement saves one LXC (204, 512 MiB *cap*) and ~15 MiB per
agent — noise against yennefer's 8 GB.

This matches what [proposal 008 §10](proposals/008-lab-dashboard.md) already
concluded when it rejected Netdata/Glances because *"Beszel already owns that
slot"*.

### The condition that would change the answer

If per-container resource metrics stopped being worth their keep — Kuma already
reports a service *down* and Homepage carries the tiles — then Beszel's remaining
job is host metrics plus alerting, which Pulse plus `smartd`/`zed`/PVE natives
could plausibly cover. The gap left behind would be **memory leaks and runaway
containers**, which nothing else currently catches. Revisit only if that gap is
judged acceptable.

## Next steps (not yet built)

- **yennefer-down blind spot: closed (2026-07-11)** — Uptime-Kuma in LXC 104
  on geralt (103 until the 2026-07-13 renumber) pings yennefer
  and checks its services (hub, PBS, Pi-hole #2)
  directly; see [uptime-kuma.md](uptime-kuma.md). Remaining gap: both nodes
  down simultaneously (power outage) — still needs an external dead-man
  heartbeat (healthchecks.io-style).
- **Docker stats: done (2026-07-11)** — agent installed in VM 150 (`ciri`,
  [docker-vm.md](docker-vm.md)); per-container metrics on the dashboard.
  Gotcha: the agent install script offers daily auto-updates — decline (house
  policy); if accepted, `systemctl disable --now beszel-agent-update.timer`.
- **GPU panel**: **live** (verified 2026-07-23). The GTX 1060 is passed through
  to ciri with the nvidia driver in the guest
  ([gpu-passthrough.md](gpu-passthrough.md)), so GPU stats come from *ciri's*
  agent (the host can no longer see the card). Beszel shows the card on ciri's
  view with power draw, utilization, and memory.
- **Grafana + Prometheus** (optional, later): compose stack in VM 150 if
  custom dashboards become wanted; coexists with Beszel, agents stay.
