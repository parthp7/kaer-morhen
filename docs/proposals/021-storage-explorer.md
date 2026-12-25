# Proposal 021 — Storage page: every disk in one view, with a breakdown

**Status:** PROPOSED 2026-12-25. Page prototype built on a one-time scan;
nothing deployed. · **Hosts:** geralt, yennefer, ciri · **Stack:** `homepage`
(extends the dashboard from [014](014-custom-lab-dashboard.md)) ·
**Files:** `configs/ciri/homepage/dash/web/storage.{html,css,js}`

## 1. Why

Storage is spread over 7 disks on 2 nodes, through ZFS, LVM-thin, ext4, zvols,
NFS and virtiofs. Answering "what is using the space?" today means `zfs list`,
`lvs`, `df`, `du` and `docker system df` on three hosts.

| Existing tool | Shows | Missing |
|---|---|---|
| Pulse, Beszel | how full pools and mounts are | what fills them |
| Dashboard Storage card | media share, scratch, PBS | the other disks, any breakdown |

**Goal:** one page that answers how full each disk is and what fills it, from
the lab down to a folder, with every byte counted once.

**Not goals:** deleting anything from the page, alerting (Beszel already alerts
at 80 %), live figures.

## 2. Alternatives

| Option | Why not |
|---|---|
| gdu `--web` | Good treemap, but one host at a time and started by hand. Still the best tool for a deep one-off look; run it with `--no-delete` |
| DiskSprawl on ciri | Has history and growth alerts, but sees only what ciri mounts: no PBS, LXCs, host roots or pool layout. First published 2026-11-15, one maintainer |
| `du` through the PVE API | The API reports volumes, never folders |

## 3. What the page shows

1. **Total** used and free, split into libraries, backups, VMs and containers, system.
2. **Worth a look:** findings from fixed rules (§5).
3. **Disks:** one card per physical disk.
4. **What's using it:** a treemap with a matching table. Click to go deeper;
   Back works, and every level has its own link.

Same rules as the 014 page: no framework, no build step, passes the existing
CSP, both themes, works on a phone.

### Counting rules

- **A byte belongs to the disk that stores it.** Movies sit under geralt
  `meteorite`; ciri's NFS mount of them is a note, not a second entry.
- **VM and LXC disks count what the pool stores,** not their maximum size.
  ciri's `/data` is a 128 GiB disk holding 53.0 GiB that takes 42.4 GiB after
  ZFS compression. Levels inside a guest use the guest's own figures and say so.
- **Hard links count once.**
- **Anything unexplained is shown** as "Not itemised", never dropped.
- Swap counts as used. ZFS reservations do not (photos: 1 TiB reserved).
- PBS chunks are deduplicated, so they can't be split per guest.
- Container images share layers, so per-image sizes can add up to more than the total.

## 4. Design

```
geralt ─┐ root timer 04:30 → /var/lib/ops/storage-scan.json
yennefer├─ ops key, word `storage-scan` (prints that file)
ciri ───┘        │
      OliveTin 05:00 → results/storage-scan-<host>.json
                 │
      dash-collector merges → results/dash/storage.json → storage.html
```

- **The scan and the read are separate.** A root systemd timer scans; the ops
  key can only print the finished file. The key gains one whitelisted word and
  can't start a scan.
- **Scanner:** one script, `scripts/ops/storage-scan.sh`, using tools already on
  the hosts: `find -xdev`, `du -x`, `lsblk`, `df`, plus `zfs`/`zpool`, `lvs` or
  `docker system df` where they exist. The PVE nodes have no `jq`, so the script
  prints raw sections and the collector parses them.
- **LXC contents** are read from the host through `/proc/<init pid>/root`.
  Stopped containers show their total only.
- **Runs on local disks only.** ciri must never scan its NFS mounts:
  `du` over NFS contributed to the hung processes described in
  [storage.md](../storage.md). `-xdev`/`-x` plus an explicit path list enforce it.
- **Gentle:** `nice`, `ionice -c3`, `TimeoutStartSec=15min`, once a night.
- **Merge** lives in the collector as a pure function with recorded fixtures,
  like the other sources in `sources.py`.

`storage.json`, schema 1. The page refuses any other schema number.

| Field | Meaning |
|---|---|
| `generated`, `hosts.<name>.ok` | age and per-host status; a failed host keeps its last figures and the page says so |
| `tree` | nested nodes |
| node `n`, `s`, `c` | name, bytes on disk, children |
| node `cap`, `k`, `cat` | capacity, kind, category (`lib`, `bak`, `guest`, `sys`) |
| node `inner` | children are measured inside the guest, so they need not add up to `s` |
| node `via`, `note` | where else it is mounted, and caveats |
| `findings` | title, text, size, path to open |

Items under 50 MiB are grouped. Today's file is about 100 kB.

## 5. "Worth a look" rules

| Rule | Finds today |
|---|---|
| Same path and size under a library on two disks | TV copy on geralt, 288 GiB |
| VM disk attached but not mounted | ciri `scsi4`, old manga disk, 2.7 GiB |
| Stopped guest that still has a disk | LXC 202, 1.0 GiB |
| Volume at 80 % or more | none |
| Reclaimable container images over 10 GB | none |

The page only points. Deletions stay manual.

> **Before the [019](019-nas-storage-expansion.md) cleanup:** 31 of the 256 files
> in geralt's TV copy are not on yennefer: South Park seasons 1 and 2, 17 GiB.
> The other 225 match by path and size (checksums not compared). Copy those 31
> first, or confirm they were removed on purpose.

## 6. Privacy

`storage.json` lists every library title. It stays behind the dashboard's
login, is git-ignored, and is never copied into fixtures. Test fixtures use
made-up names.

## 7. Phases

| # | Work | Done when |
|---|---|---|
| 0 | Page prototype | ✅ built 2026-12-25 on real figures |
| 1 | `storage-scan.sh`, timer, dispatcher word | user deploys; the word returns a complete scan from all 3 hosts and the run time is noted |
| 2 | Collector merge + tests, OliveTin job | host totals match `zpool list` / `df` within 1 % |
| 3 | Deploy page, Storage card links to it | checked on PC and phone, both themes |
| 4 | Failure check | with one host's scan missing, the page keeps old figures and names the host |
| 5 | History: one summary row per night, growth per disk and top folder | after about 2 weeks of nightly scans |

**Rollback:** remove the word, the timer and the OliveTin job, and restore
`app.js`. The rest of the dashboard doesn't depend on any of it.

## 8. Decisions needed

1. **How often to scan.** Recommended: nightly. A "Scan now" button would mean
   letting the ops key start root work.
2. **File names or folders only.** Recommended: keep files over 50 MiB, as in
   the prototype. Folders only would hide episode and movie file names.
3. **History (phase 5).** Recommended: yes, after phase 4.

## 9. Prototype limits

- Built from one read-only scan on 2026-12-25 by a throwaway script; phase 2
  replaces it. The findings were computed for that scan, and their wording was
  written by hand.
- ciri was scanned without root, so 1.3 GiB of `/data` shows as "Not readable
  without root". Phase 1 runs as root.
