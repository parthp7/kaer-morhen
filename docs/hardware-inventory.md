# Homelab Hardware Inventory

Cluster **kaermorhen** — repurposed laptops running Proxmox VE.
FQDN pattern: `<node>.kaermorhen.internal` (renamed from `….home.arpa`
2026-07-12 — Apple resolvers refuse `home.arpa`, see [dns.md](dns.md) gotchas)

Real IPs/serials/UUIDs referenced below are placeholders (`<NAME>`) resolved in the
git-ignored `secrets.local.yaml` at the repo root, per `CLAUDE.md`.

Last verified against live hosts: 2026-07-08 (`hostnamectl`, `lscpu`, `lsblk`, `lspci` on
each node over SSH). Software versions re-verified 2026-09-09 (`pveversion`, `uname -r`)
— hardware itself not re-scanned.

## Cluster summary

| | geralt | yennefer |
|---|---|---|
| Model | MSI GP63 Leopard 8RE | HP Laptop 15-bs0xx |
| CPU | Intel Core i7-8750H @ 2.20GHz (6C/12T) | Intel Core i3-6006U @ 2.00GHz (2C/4T) |
| Memory | 32 GB (2× 16 GB SODIMM DDR4 2667 MT/s) | 8 GB SODIMM DDR4 2133 MT/s |
| GPU (dGPU) | NVIDIA GeForce GTX 1060 Mobile (GP106M, 6 GB) | none |
| GPU (iGPU) | Intel UHD Graphics 630 | Intel HD Graphics 520 |
| Boot storage | 256 GB NVMe SSD | 256 GB SATA SSD |
| Extra storage | 500 GB NVMe SSD + 1 TB HDD | 1 TB HDD |
| Primary NIC | Killer E2400 GbE | Realtek RTL8111/8168/8211/8411 GbE |
| Wireless | Intel CNVi WiFi (Cannon Lake PCH) | Realtek RTL8723DE 802.11b/g/n |
| Boot mode | UEFI | UEFI |
| Proxmox VE | 9.2.11 (kernel 7.0.14-12-pve, Debian 13 trixie) | 9.2.11 (kernel 7.0.14-12-pve, Debian 13 trixie) |
| Management IP | `<GERALT_IP>` (vmbr0) | `<YENNEFER_IP>` (vmbr0) |

## Node: geralt

- **Role**: Proxmox VE node
- **Model**: MSI GP63 Leopard 8RE (15.6" gaming laptop chassis, Coffee Lake generation)
- **Serial / Product UUID**: `<GERALT_SERIAL>` / `<GERALT_UUID>`
- **Firmware**: E16P5IMS.110 (2019-05-20), UEFI boot; EC firmware 16P5EMS1.109 (read
  from EC RAM offset 0xA0). Secure Boot disabled 2026-07-12 — it forced kernel lockdown
  `integrity`, which blocks raw EC access (`ec_sys write_support=1`); Proxmox doesn't
  need it. BIOS "Wake up On LAN S5" enabled the same day, but WoL does not work on this
  node — see notes below.
- **Battery**: MSI BIF0_9, Li-ion, 64% of design capacity remaining (3150/4902 mAh),
  0 charge cycles reported, currently reports "Full" — verified 2026-07-08. No charge
  cap possible on this hardware — see battery note below

**CPU**
- Intel(R) Core(TM) i7-8750H @ 2.20GHz — 6 cores / 12 threads, max 4.1 GHz, 9 MiB L3
- Runs hot for its load (throttles at about 5 % average use); power policy
  changed 2026-10-21 and a repaste is pending. See [geralt-thermals.md](geralt-thermals.md).

**Memory**
- **32 GB total** — both SODIMM slots populated, dual-channel, dual-rank,
  running at the full rated 2667 MT/s with no BIOS downclock (upgraded
  2026-07-31, verified via `dmidecode -t memory`):

| Slot | Vendor | Part number | Size | Rank | Configured |
|---|---|---|---|---|---|
| ChannelA-DIMM0 (BANK 0) | Samsung | `M471A2K43CB1-CTD` | 16 GB | 2 | 2667 MT/s |
| ChannelB-DIMM0 (BANK 2) | Micron | `16ATF2G64HZ-2G6E1` | 16 GB | 2 | 2667 MT/s |

  Mixed vendors but identical spec — both dual-rank DDR4-2667, so the pair runs
  symmetric in dual channel. Note the delivered part is **not** what was ordered
  (proposal 002 §5 specifies SK Hynix `HMA82GS6CJR8N-VK`); the seller shipped the
  equivalent Micron module. Functionally interchangeable here.

  This node has **no ECC and no EDAC memory controller** (`EDAC MC: Ver: 3.0.0`
  loads but registers no MC), so there are no correctable-error counters: memory
  faults surface only as MCE/oops/crashes, which makes memtest86+ the only real
  verification tool here.

- **Memory verified 2026-07-31 — memtest86+ 7.20, 2 full passes, 0 errors**
  across all 32 GB. `memtest86+` is already installed on geralt and GRUB carries
  the entries, so re-running it needs no setup:

  1. Reboot, hold `Esc`/`Shift` for the GRUB menu (if you land at a bare `grub>`
     prompt, type `normal` to get back to the menu).
  2. Choose **`Memory test (memtest86+x64.efi)`** — not `ia32` (32-bit, won't
     cover 32 GB), not the `serial console` variants (no serial rig on this node).
  3. Confirm the CPU mode is parallel/all-cores, then let it loop for **≥2 full
     passes** — roughly 1–1.5 h per pass on 32 GB of DDR4-2667.

  Requires Secure Boot to stay disabled (it is, since 2026-07-12) or the EFI
  binary won't load. memtest has no network: results are read off the laptop
  panel, and geralt is physical-access-only for power-on (no WoL). Plan it as a
  maintenance window — `uptime-kuma` lives on geralt, so monitoring goes blind
  for the duration, while DNS and Tailscale fail over to yennefer's `pihole-2` /
  `tailscale-1`.

- **Do not re-diagnose the 2026-07-31 boot hangs as a RAM fault.** Installing
  the second stick coincided with a burst of ~90 s host hangs, which looked
  like a bad DIMM but was not. Root cause was the Optimus dGPU D3cold /
  ACPI `PGON` bug — full writeup in
  [gpu-passthrough.md](gpu-passthrough.md) gotchas. Evidence that exonerated the
  RAM: the identical crash signature had already appeared on **2026-07-28
  22:13 and 22:20**, three days before the stick arrived; across 12 retained
  boots there were zero oops / BUG / bad-page / machine-check events and an
  empty `pstore`; kernel taint stayed `4097` (ZFS out-of-tree + proprietary
  only, MCE and oops bits clear); and both DIMMs train at full speed. The
  chassis-opening simply forced enough power cycles to expose an intermittent
  race that had been latent since at least 07-28.

**GPU**
- NVIDIA GeForce GTX 1060 Mobile (GP106M rev a1, 6 GB GDDR5) — VFIO-passed to
  VM 150 (`ciri`) since 2026-07-16 for transcoding/AI workloads; host-side it is
  bound to `vfio-pci` and invisible to tools. See [gpu-passthrough.md](gpu-passthrough.md)
- Intel UHD Graphics 630 (integrated, CoffeeLake-H GT2)

**Storage**

| Device | Type | Size | Model | Role |
|---|---|---|---|---|
| nvme1n1 | NVMe SSD | 256 GB (238.5 GiB) | WDC PC SN520 SDAPNUW-256G | Proxmox boot drive (`pve` VG: root/swap/data-thin) |
| nvme0n1 | NVMe SSD | 500 GB (465.8 GiB) | KINGSTON SNVSE500G | ZFS pool `silver` — guest (VM/LXC) disks |
| sda | HDD, SATA | 1 TB (931.5 GiB) | Seagate ST1000LM049-2GH172 | ZFS pool `steel` — manga, books, dumps (see [storage.md](storage.md)) |
| sdc² | HDD, USB 3.0 (UAS), PiBOX dock (ASMedia 174c:225c) | 4 TB (3.64 TiB) | WD Red Plus WD40EFZZ-68CPAN0 (CMR), serial `<GERALT_HDD4T_SERIAL>`, dock `<GERALT_DOCK_SERIAL>` | **Drive A** — ZFS pool `meteorite`: movies (`/mnt/media`) + Immich photos. Burn-in PASS 2026-12-06; kept awake by `disk-keepawake@` ([proposal 019](proposals/019-nas-storage-expansion.md)) |
| ~~sdb/sdc¹~~ | HDD, USB 3.0 | 1 TB (931.5 GiB) | Seagate Backup Plus Slim (SRD00F1) | **Retired from the lab 2026-12-11** (proposal 019) — now the user's portable drive. Was ext4 `media` at `/mnt/media`, the lab's main source of unplanned outages; the section below is kept as history. |

² Address drive A by `/dev/disk/by-id/ata-WDC_WD40EFZZ-68CPAN0_<GERALT_HDD4T_SERIAL>`
(the drive's serial; `usb-*` links carry the dock's) or by pool name, never `/dev/sdX`.

¹ The device node is **not stable**: the USB bridge re-enumerates on every drop, so
the disk has appeared as both `sdb` and `sdc`. Always address it by
`/dev/disk/by-id/usb-Seagate_BUP_Slim_BK_<MEDIA_USB_SERIAL>-0:0` or `LABEL=media`,
never by `/dev/sdX`.

**External media disk (USB) — full catalogue (historical: retired 2026-12-11)**

Identified 2026-08-03 while root-causing the second media outage. The two
label numbers (`SRD00F1`, `1K9AP1-502`) identify the **external assembly only** —
neither names the bare drive inside, which matters because the bare drive's
recording technology is the root cause of the outages.

| Field | Value | Source |
|---|---|---|
| Product | Seagate Backup Plus Slim 1 TB, Black | retail label |
| Seagate model | `SRD00F1` | retail label (family-wide designator, 500 GB–5 TB) |
| Part number | `1K9AP1-502` | retail label (1 TB Black Slim SKU) |
| Purchased | March 2018 (Amazon) | order history |
| Chassis | 7 mm "Slim" | device string `BUP Slim BK` |
| USB VID:PID | `0bc2:ab24` | `lsusb` |
| Bridge firmware | rev `0304` | `smartctl -i -d scsi` |
| Serial | `<MEDIA_USB_SERIAL>` | `udevadm info` |
| Capacity | 1,000,204,885,504 B (931.5 GiB) | `smartctl -i -d scsi` |
| Sectors | 512 logical / 4096 physical | kernel log |
| Link | SuperSpeed 5 Gbps, xHCI bus 2 port 3 | `lsusb -t` |
| Driver | `uas`, `queue_depth 30`, `max_sectors_kb 512` | sysfs |
| Filesystem | ext4, `LABEL=media`, `errors=remount-ro` | `dumpe2fs -h` |
| Lifetime writes | 282 GB (as of 2026-08-03) | `dumpe2fs -h` |

**Internal bare drive — CONFIRMED 2026-08-04** by clearing the ATA pass-through
block (see the UAS quirk below) and reading the drive directly. The earlier
inference — `ST1000LM035` or `ST1000LM048`, DM-SMR either way — was correct:

| Field | Value |
|---|---|
| Device model | **`ST1000LM035-1RK172`** |
| Model family | Seagate Mobile HDD ("Rosewood") |
| Recording | **DM-SMR (shingled)** — Rosewood is exclusively SMR |
| Drive serial | `<MEDIA_HDD_SERIAL>` (distinct from the enclosure serial) |
| Firmware | `SBM3` |
| WWN | `5 000c50 0b0497b19` |
| Rotation / form factor | 5400 RPM, 2.5", 7 mm |
| SATA | 3.1, 6.0 Gb/s capable (bridge negotiates 3.0 Gb/s) |

**SMART health, first ever reading (2026-08-04) — the media is clean:**

| Attribute | Raw | Reading |
|---|---|---|
| Overall self-assessment | — | **PASSED** |
| `Reallocated_Sector_Ct` | **0** | no bad sectors |
| `Current_Pending_Sector` | **0** | none awaiting reallocation |
| `Offline_Uncorrectable` | **0** | — |
| `Reported_Uncorrect` | **0** | — |
| `UDMA_CRC_Error_Count` | **0** | SATA link integrity perfect |
| SMART error log | — | **No Errors Logged** |
| `Power_On_Hours` | 1687 | ~70 days powered in 8.4 years — barely used |
| `Power_Cycle_Count` | 311 | — |
| `Load_Cycle_Count` | 15064 | fine against a ~600k rating |
| `Temperature_Celsius` | 39 | min/max 26/45 — fine |
| `Head_Flying_Hours` | 317 | mostly idle/parked |
| **`Command_Timeout`** | **65557** | **value 100, worst 98 — the one degraded counter** |

**Read this table the right way.** Every *media* health counter is pristine zero,
while `Command_Timeout` is nonzero and is the only attribute whose `WORST` has
dropped below 100. That is the diagnosis in one line: **nothing is wrong with the
platters; commands are failing to complete in time.** It corroborates the SMR-stall
→ UAS-timeout → bus-drop chain in [storage.md](storage.md) from the drive's own
telemetry.

**Do not be alarmed by `Raw_Read_Error_Rate` (233696008) or `Seek_Error_Rate`
(12426425).** On Seagate drives these raw fields are packed counters
(errors / total operations), not error tallies. Both normalised values sit well
above their thresholds (084 vs 006, 071 vs 045). They are normal and are recorded
here so they are not "discovered" and re-investigated later.

**Consequence: the drive does not need replacing on health grounds.** It is young
(1687 h), unworn, and defect-free. The problem is architectural — SMR write stalls
meeting a strict UAS command timeout — which is why disabling UAS (below) is the
targeted fix rather than new hardware.

**Known limitations (do not re-diagnose these):**

- **RESOLVED 2026-08-04 — SMART now works.** `usb-storage.quirks=0bc2:ab24:u`
  makes `uas` decline the device (it binds `usb-storage`/BOT instead) **and**
  clears the vendor-wide `US_FL_NO_ATA_1X`, so `smartctl -d sat` works and
  `smartd` can finally monitor this disk. Verified: `lsusb -t` shows
  `Driver=usb-storage`, `/sys/module/usb_storage/parameters/quirks` =
  `0bc2:ab24:u`. The historical limitation is kept below for context.
- **SMART was blocked by the kernel, not by the enclosure.** Linux commit
  [`7fee72d`](https://github.com/torvalds/linux/commit/7fee72d5e8f1e7b8d8212e28291b1a0243ecf2f1)
  applies `US_FL_NO_ATA_1X` to **every** Seagate device by vendor ID
  (`idVendor == 0x0bc2`), because most Seagate bridges hang on ATA12. So
  `smartctl -d sat` fails with `unsupported field in scsi command`, and only
  generic `-d scsi` works (`SMART Health Status: OK`, but
  `Error Counter logging not supported` and no self-test support). This is
  overridable — see the runbook in [storage.md](storage.md).
- **Consequence (historical — resolved, see above)**: while `US_FL_NO_ATA_1X`
  applied, `smartd` silently monitored nothing on this disk and there were **no
  reallocated/pending-sector counters** for it. Since the quirk, geralt's
  `/etc/smartd.conf` carries an **explicit device line** for it — `DEVICESCAN`
  alone is not enough, because it enumerates the disk as SCSI and never tries
  `-d sat`:

  ```
  /dev/disk/by-id/usb-Seagate_BUP_Slim_BK_<MEDIA_USB_SERIAL>-0:0 -d sat -a -n standby,q -m <nomailer> -M exec /usr/local/bin/smartd-ntfy.sh
  ```

  By-id, never `/dev/sdX` — the kernel name is exactly what changes across a bus
  drop ([storage.md](storage.md)). geralt only; yennefer has no USB disk and
  keeps the bare `DEVICESCAN` line
  ([scripts/monitoring/README.md](../scripts/monitoring/README.md)).
- **No per-device UAS quirk**: `0bc2:ab24` is absent from the kernel's
  `unusual_uas.h` (only `0bc2:331a` "Expansion Desk" is listed), so `uas` always
  binds and nothing is auto-mitigated.
- **Cable replaced 2026-09-11** (fresh cable, replacing the one borrowed from another
  drive during the 09-02 connector fix). Baseline on the new cable: **119 MB/s**
  sequential read, SuperSpeed 5000M, `Command_Timeout` 65558. Six self-healed bus
  drops occurred between 09-02 and 09-08 and raised **no alerts** — judge link health
  from `media-link-health.sh`'s rolling drop counter, never from the absence of mount
  notifications. Full analysis and the ≥7–10 day verification bar:
  [storage.md](storage.md#postscript-2026-09-11--the-residual-drop-source-and-the-cable-fitted).
- **SMR write behaviour is the root cause** of the 2026-07-26 and 2026-08-03
  outages: the small CMR persistent cache exhausts under sustained write, forcing
  read-modify-write on shingled tracks; commands stall for seconds; the UAS
  command timeout fires (`uas_zap_pending … inflight: CMD`) and the bridge drops
  off the bus (`cmd cmplt err -108`). Full analysis in
  [storage.md](storage.md#incident-2026-08-03--usb-bus-drop-under-sustained-write-smr).

**Network**
- Ethernet: Qualcomm Atheros Killer E2400 Gigabit Ethernet Controller (rev 10) — bridged
  as `vmbr0`, IP `<GERALT_IP>/24`.
  **Known defective under sustained inbound load (RCA 2026-08-24):** drops ~5% of
  received packets to RX FIFO overflow, which is invisible on the LAN (26–65 MB/s)
  but collapses WAN throughput ~500× at 172 ms RTT (126 kB/s from a mirror yennefer
  pulls at 6.7 MB/s). `alx` exposes no ring or coalescing controls, so it is not
  tunable. Two adjacent defects were fixed and were *not* the cause: ASPM L0s (a
  3.9-million-error PCIe storm, now 0/hr) and 802.3x flow control. Full analysis and
  mitigations: [geralt-nic-throughput.md](geralt-nic-throughput.md).
- Wireless: Intel Corporation Cannon Lake PCH CNVi WiFi (rev 10) — present, unused
  (interface down)

## Node: yennefer

- **Role**: Proxmox VE node
- **Model**: HP Laptop 15-bs0xx (15.6" consumer laptop chassis, Skylake generation)
- **Serial / Product UUID**: `<YENNEFER_SERIAL>` / `<YENNEFER_UUID>`
- **Firmware**: F.52 (2019-03-04), UEFI boot
- **Battery**: HP PABAS0241231, Li-ion, 86% of design capacity remaining (2440/2850 mAh),
  0 charge cycles reported, currently reports "Full" — verified 2026-07-08. No charge
  cap possible on this hardware — see battery note below. Battery is externally
  removable (bottom latch) if it ever degrades badly

**CPU**
- Intel(R) Core(TM) i3-6006U @ 2.00GHz — 2 cores / 4 threads, fixed 2.0 GHz (no Turbo), 3 MiB L3

**Memory**
- 8 GB SODIMM DDR4 @ 2133 MT/s

**GPU**
- No dedicated GPU
- Intel HD Graphics 520 (integrated, Skylake GT2)

**Storage**

| Device | Type | Size | Model | Role |
|---|---|---|---|---|
| sdb | SSD, SATA, M.2 2280, DRAM-less | 256 GB (238.5 GiB) | EVM `EVMM2/256GB`, fw HDFEF3.4 (since 2026-11-16) | Proxmox boot drive (`pve` VG: root 69 G / swap 7.7 G / data-thin 141 G); all yennefer guest disks on `local-lvm` |
| sda | HDD, SATA | 1 TB (931.5 GiB) | WDC WD10JPVX-60JC3T1 | ext4 `backup` at `/mnt/backup` — PBS datastore + vzdump (see [storage.md](storage.md)) |
| sdc | HDD, USB 3.0 (UAS), PiBOX dock (ASMedia 174c:1153) | 4 TB (3.64 TiB) | WD Red Plus WD40EFZZ-68CPAN0 (CMR), serial `<YENNEFER_HDD4T_SERIAL>`, dock `<YENNEFER_DOCK_SERIAL>` | **Drive B** — `archive` 1 TiB (restic: photos + books) + `media-b` 2.6 TiB (TV, NFS to ciri). Burn-in PASS 2026-12-06; kept awake ([proposal 019](proposals/019-nas-storage-expansion.md)) |
| sr0 | DVD-RW (SATA) | 1 GB (media dependent) | HP DVDRW GUE1N | Unused optical drive |

Note: the boot SSD on this node is SATA (`/dev/sdb`, `ID_BUS=ata`, no NVMe controller
present on the PCI bus) — the M.2 slot on this chassis is SATA-only, unlike geralt's
true NVMe drives.

**2026-11-05: the boot SSD dropped off the SATA bus** (`DID_BAD_TARGET` on every
LBA, root ext4 aborted, PBS/Beszel/Pulse down ~1¾ h). A power cycle recovered it
and SMART is clean. SATA link power management on its port (`host2`) has been set to
`max_performance` as the suspected trigger. If it drops again with that setting,
replace the SSD. Full record: [storage.md](storage.md) § Incident 2026-11-05.

**2026-11-06: it dropped again, with ALPM at `max_performance`,** so ALPM is ruled out.
Replacement is **on hold**: the drive ran 70 days clean on kernel `7.0.14-12` and failed
twice in four days on `7.0.14-26`, and geralt froze on the same kernel the same morning.
`7.0.14-12` was pinned on both nodes on 2026-11-06 for a test running to ~11-20.
Replace the SSD if it drops on that kernel. Full record:
[storage.md](storage.md) § Incident 2026-11-06.

**2026-11-16: SSD REPLACED.** The drive dropped a third time on the pinned `-12` kernel
(11-10), which rules out the kernel. On 11-15 the fault was reproduced on demand: a
full `dd` read hung the controller at the **same LBA, ~2.71M, every run**, inside
`pve-swap`, even after a reseat. The replacement is an **EVM `EVMM2/256GB`**. It
passed a full write and read-back burn-in, then got a fresh PVE 9.2 install with the
config and guests restored ([proposal 013](proposals/013-yennefer-ssd-replacement.md)).

What to know about the new drive:
- **Sustained writes:** it's DRAM-less, with ~90 GB of SLC cache, then a steady ~49 MB/s.
- **Reads:** ~270 MB/s.
- **Misleading SMART fields:** the Device Statistics "endurance used" (read 91, then
  73) and the temperature (shows -41 °C) are firmware junk. Track wear with
  attributes 165/167 (max/avg erase count) instead.
- **No SMART error log:** the drive doesn't support one.
- **Old drive:** the NFORCE is kept labelled until ~2026-11-30, then retired.

**Network**
- Ethernet: Realtek RTL8111/8168/8211/8411 PCI Express Gigabit Ethernet Controller
  (rev 15) — bridged as `vmbr0`, IP `<YENNEFER_IP>/24`
- Wireless: Realtek RTL8723DE 802.11b/g/n PCIe Adapter — present, unused (interface down)

## Switch

- **Model**: TP-Link TL-SG108E — 8-port Gigabit "Easy Smart" switch
- **Hardware version**: **V6**. The rear label reads `IN/6.8`, which is TP-Link's
  `Region Code/X.X` label format — region IN (India), hardware version 6.8. Their
  version-equivalency rule folds sub-versions into the primary (`Vx.6`/`Vx.8`/`Vx.9`
  → `Vx.0`), so **every V6 spec and firmware applies**. Confirmed against TP-Link's
  V6 download page; the latest published firmware is
  `TL-SG108E(UN)_V6_1.0.0 Build 20230218` (not applied — the unit still ships its
  factory build). **Upgrading is deliberately deferred** until the VLAN work in
  [network.md](network.md) actually starts — there is nothing to gain before then,
  and an interrupted flash on this model is a documented way to lose the web UI
  permanently. Record this, because version-blind advice about this model is
  frequently wrong: V1 has no web UI at all, and V1–V3 take a different supply
  voltage (see below).
- **Serial / MAC**: `<SWITCH_SERIAL>` / `<SWITCH_MAC>`
- **Type**: Easy Smart (L2 lite-managed) — web GUI management, not CLI/SSH-managed.
  Supports port-based/802.1Q VLANs (up to 32), port-based & 802.1p/DSCP QoS (4 queues),
  port mirroring, static link aggregation (LAG), IGMP snooping, and broadcast storm
  control. Switching capacity 16 Gbps, 4K MAC address table.
- **Ports**: 8x 10/100/1000 Mbps RJ45
- **Management IP**: `<SWITCH_IP>`
- **Port assignments**:

| Port | Connection |
|---|---|
| 1 | Uplink — input from router |
| 2–6 | Unused |
| 7 | geralt |
| 8 | yennefer |

### Power requirement — verified 2026-09-04 against the TP-Link V6 spec sheet

| Field | Value |
|---|---|
| Adapter output | **5 VDC / 0.6 A** (3 W DC) |
| Max power consumption | 3.68 W @ 220 V/50 Hz |
| Max heat dissipation | 12.55 BTU/h |
| DC barrel connector | **3.5 × 1.35 mm, centre positive** |
| AC side | 2-pin Type C wall wart, fits a Type D 5 A socket |

Two traps, both version-linked — check the hardware version before buying anything
that plugs into this switch:

- **V1–V3 take 9 VDC / 0.6 A.** This unit is V6, so 5 V is correct. Never source a
  replacement adapter or a DC UPS from the model name alone.
- **The barrel is 3.5 × 1.35 mm, not the ubiquitous 5.5 × 2.1 mm.** Nearly every
  generic adapter and every router mini-UPS sold in India terminates in 5.5 × 2.1 mm
  and will not physically fit without a pigtail.

With only 3 of 8 ports linked (uplink + geralt + yennefer) real draw sits well under
the 3.68 W ceiling — budget **~1.5–2.5 W** when sizing backup.

### DC power backup — as-built 2026-09-11

**The switch runs from a USB port on yennefer**, through a USB-A → DC 3.5 × 1.35 mm
cable, instead of its own wall adapter. yennefer's laptop battery is now the switch's
UPS.

Why this is sufficient: the switch draws 5 V at ≤0.6 A (3.68 W worst case, ~1.5–2.5 W
real with three ports linked) and a USB 3.0 port supplies 5 V at 900 mA. The job is
only to bridge the **5–10 minute** transfer between mains and the building's backup
generator — about **0.33 Wh**, trivial for a laptop battery.

What it closes: with the ISP GPON router already on its own mini-UPS
([proposal 007 §7](proposals/007-ups-power-protection.md)) and both nodes carrying
laptop batteries, the switch was the last unprotected link in the chain. It no longer
is, for the price of one cable.

**Accepted trade-off — do not re-litigate.** This couples the entire LAN to yennefer:
if yennefer loses power or is shut down, the switch dies and every host loses
connectivity, geralt and all guests included. It was chosen deliberately over a
₹900–1,200 standalone mini-UPS, on the grounds that both laptops sit on mains and any
node-down event is already an on-site investigation. Whole-lab downtime in that case
is tolerated by choice.

**VALIDATED 2026-09-12 — and it fixed a bigger fault than expected.** Before the
USB cable, geralt and yennefer were losing link **at the same second**, repeatedly.
Simultaneous loss on both nodes means the common element: **the switch itself was
rebooting.** yennefer's `Link is Down` → `Link is Up` gaps were 35–68 s, i.e. its
boot time.

| Date | Paired events (both nodes) |
|---|---|
| 09-03 | 07:20:41, 07:26:32 |
| 09-04 | 01:58:59, 02:10:53, 02:28:37, 02:33:42 |
| 09-06 | 18:02:03, 18:15:05, 20:47:02, 20:51:16 |
| 09-07 | 07:09:29, 07:25:20, 15:59:50, 16:11:05 |
| 09-09 | 09:45:33, 09:53:22, 10:25:54 |
| 09-10 | 18:07:39, 18:16:23 |
| 09-11 | 20:33:01 (last one — cable went in at 20:33:40) |

Note the **shape**: they arrive in *pairs 10–15 minutes apart* — mains dropping
(generator starts), then the transfer back. Roughly **two switch outages per day**,
which is precisely the fault the cable was bought for and which nothing in the lab
was alerting on.

**Since 2026-09-11 20:33:40, yennefer has recorded zero link events** (verified
25.5 h later). No switch reboots. The USB feed is stable and the arrangement works.

**Do not read geralt-only link flapping as a switch-power problem.** geralt
flapped 9 times in 42 s on 09-11 21:11–21:12 and twice on 09-12 04:20 while
yennefer stayed untouched, and those bursts are seconds apart rather than the
35–68 s of a switch reboot. That is geralt's own link — cable, switch port 7, or
the known `alx` defect — tracked in
[geralt-nic-throughput.md](geralt-nic-throughput.md#8-link-flapping-geralt-only-open-2026-09-12).

Alternatives priced 2026-09-04, kept in case the trade-off is ever revisited:

| Option | Cost | Note |
|---|---|---|
| Bem ANAVARATA 54ANA-5V + 5.5×2.1→3.5×1.35 pigtail | ~₹985 | Native 5 V output |
| Geonix Trot R7 (USB 5 V/2 A out) + USB→DC cable | ~₹1,158 | USB route avoids the niche pigtail |
| Resonate RouterUPS CRU5V | ₹1,799+ | BIS-certified, chronically out of stock |

**Never buy a 12 V mini-UPS for this switch.** Oakter Basic (₹949), Catvision (₹849),
Cuzor (₹1,499) and most cheap units are 12 V only, and 12 V into a 5 V switch destroys
it. They are also the top results for "router mini UPS", which makes this the easiest
mistake to make here.

## Proxmox-specific notes

- Both nodes run Proxmox VE 9.2.11 on Debian 13 (trixie), kernel 7.0.14-12-pve, and boot
  UEFI. (Built on 9.2.4 / 7.0.14-4-pve; both converged on the 2026-08-24 maintenance
  pass, with 7.0.14-4-pve-signed retained as the rollback kernel. Software versions
  move — [maintenance.md](maintenance.md)'s registry is the authority, not this file.)
- Neither node has out-of-band management (no IPMI/BMC/iDRAC) — being consumer laptops,
  remote power-cycling depends on OS-level tools (WoL if enabled) or physical access.
  Keep this in mind for outage runbooks.
- WoL tested 2026-07-12: **geralt cannot be woken remotely.** With BIOS "Wake up On LAN
  S5" enabled and ERP disabled, a magic packet from yennefer did not wake it from a
  clean shutdown. Root cause: the Killer E2400's `alx` driver has no WoL support in
  mainline kernels (removed years ago over spurious-wake bugs), so the OS never arms
  the PHY, and the firmware doesn't arm it on its own. geralt is physical-access-only
  for power-on. **yennefer tested 2026-07-13: also cannot be woken.** Opposite failure
  layer to geralt: the `r8169` driver armed fine (`ethtool -s nic0 wol g`, confirmed
  `Wake-on: g`) and the PHY stayed powered through S5 (switch link LED lit), but two
  bursts of magic packets (UDP 7+9, subnet + limited broadcast) did not wake it — the
  consumer HP firmware simply has no S5 wake path, and F10 setup offers no WoL toggle.
  One untried long-shot: enabling the BIOS "Network Boot" (PXE) option sometimes
  powers the wake path on consumer firmware — deliberately skipped, WoL judged not
  worth another test cycle for this lab. **Accepted: both nodes are
  physical-access-only for power-on**; remote resilience comes from the service
  layer instead (Pi-hole pair, Tailscale subnet-router pair — failover of both
  proven in the same 2026-07-13 outage drill, see [dns.md](dns.md) /
  [tailscale.md](tailscale.md)).
- Both nodes use LVM-thin (`pve` VG) for the boot/root pool. Data disks were rebuilt
  2026-07-09: geralt runs single-disk ZFS pools `silver` (500 GB NVMe, guests) and
  `steel` (1 TB HDD, bulk); yennefer's 1 TB HDD is ext4 at `/mnt/backup` (backup
  target). Full layout and build runbook: [storage.md](storage.md).
- geralt's GTX 1060 is passed through to VM 150 (`ciri`) as of 2026-07-16
  (Jellyfin transcoding, Immich ML, local AI inference) — runbook and gotchas
  in [gpu-passthrough.md](gpu-passthrough.md).
- Laptop chassis implies real constraints vs. rack hardware: no redundant PSU, limited
  cooling under sustained load. Both batteries report "Full" and act as an incidental
  UPS, though geralt's is down to 64% of design capacity (yennefer 86%) — worth
  monitoring for further degradation but not an immediate concern (0 charge cycles
  logged on both, consistent with sitting on AC power as servers).
- Battery charge cap (80%) investigated 2026-07-12: **not achievable in software on
  either node**; accepted the batteries sitting at 100% as the cost of the incidental
  UPS. Details, so this isn't re-litigated:
  - geralt: neither battery exposes `charge_control_end_threshold` in sysfs. The
    in-kernel `msi-ec` driver doesn't list EC firmware `16P5EMS1`; the upstream
    [msi-ec](https://github.com/BeardOverflow/msi-ec) project knows the MS-16P5 EC
    family (`16P5EMS1.103`, GE63 Raider 8RE) and marks `charge_control_address` as
    unsupported. Both known MSI threshold registers (`0xEF`, `0xD7`) read 0x00 in an
    EC dump. Untried fallback: booting Windows once and setting Dragon Center
    "Battery Master" (stores its setting in the EC; may not survive full power drain).
  - yennefer: consumer HP firmware has no charge-limit mechanism — `hp-bioscfg`
    exposes only `Sure_Start`, no Battery Health Manager (business lines only), and
    `hp_wmi` has no threshold support. Physical fallback: the battery is removable.
- Lid-switch suspend risk: both nodes set `HandleLidSwitch=ignore`,
  `HandleLidSwitchExternalPower=ignore`, and `HandleLidSwitchDocked=ignore`, so closing
  the lid does not suspend either host.
  - geralt: set in `/etc/systemd/logind.conf` itself.
  - yennefer: set in the drop-in `/etc/systemd/logind.conf.d/lid-ignore.conf`
    (re-added 2026-11-19). The 2026-11-16 fresh PVE install reset `logind.conf` to
    its defaults, so for three days closing the lid would have suspended yennefer and,
    with the switch USB-powered from it, taken down the LAN. The drop-in survives
    package updates to `logind.conf`. Any reinstall must re-create it (see
    [013 part 2, B5](proposals/013-yennefer-ssd-replacement.md)).
  - Check: `systemd-analyze cat-config systemd/logind.conf | grep '^HandleLid'`.
  - Sleep targets (`sleep`/`suspend`/`hibernate`/`hybrid-sleep`) are **not** masked
    on either node, by choice (2026-11-19). The lid setting is the only safeguard, so
    `systemctl suspend` still works.
- Wi-Fi radios: on both nodes the driver is loaded and `rfkill` reports neither a soft
  nor hard block (`iwlwifi`/`iwlmvm` on geralt, `rtw88_8723de` on yennefer) — the
  adapters are not disabled at firmware/rfkill level, they're simply administratively
  down and unconfigured in Proxmox (no bridge/interface config), i.e. wired-only by
  choice, not by restriction.
