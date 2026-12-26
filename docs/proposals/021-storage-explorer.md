# Proposal 021 — Storage page: every disk in one view, with a breakdown

**Status:** DEPLOYED 2026-12-25 and checked live. First nightly run OK
(04:30, 2026-12-26). Open: a live check of a failed host. · **Hosts:** geralt, yennefer, ciri ·
**Stack:** `homepage` (extends the dashboard from [014](014-custom-lab-dashboard.md)) ·
**Files:** `scripts/ops/storage-scan.{sh,py}`,
`configs/ciri/homepage/olivetin/scripts/collect-storage.sh`,
`configs/ciri/homepage/dash/collector/dash/storage.py`,
`configs/ciri/homepage/dash/web/storage.{html,css,js}`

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
4. **Growth:** used space over time, per disk, and which folders changed.
5. **What's using it:** a treemap with a matching table. Click to go deeper;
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
OliveTin "Scan storage now"  (04:30 nightly, or the button)
   └─ ssh <host> storage-scan   → results/storage-scan-<host>.json   ×3, at once
   └─ last: results/storage-status.json
dash-collector sees the new status → results/dash/storage.json
                                   → results/dash/storage-history.json (+1 row)
storage.html checks for a new scan every minute
```

- **One action, no timers on the hosts.** The first draft had a systemd timer
  per host and an ops key that could only read the result. Scan now means the
  key must be able to start a scan, so the nightly run uses the same path. The
  word takes no arguments, writes nothing but a lock file, refuses to run twice
  at once and stops after 10 minutes.
- **Scan now** links to OliveTin, which has its own login. The page itself stays
  static and can't start anything.
- **Scanner** is Python, standard library only; all three hosts have it. One pass
  gives sizes, hard links and large files together.
- **Files from 50 MiB are listed by name.** Smaller ones only count towards their
  folder. Folders are listed from 10 MiB (1 MiB in the top 3 levels).
- **Not walked:** PBS chunks and Docker's image store, both thousands of
  hash-named files. PBS gets the file system's remaining space; images come from
  `docker system df`.
- **LXC contents** are read from the host. A stopped LVM container shows its
  total only.
- **Never over NFS.** ciri skips its NFS and virtiofs mounts by type: `du` over
  NFS contributed to the hung processes in [storage.md](../storage.md).
- **History:** every scan for 7 days, then the last of each day for 2 years.
  Folders from 1 GiB are tracked for 100 days, about 9 kB a scan. A host whose
  scan failed is left out of that row, not repeated.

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

Today's file is about 190 kB.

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

## 7. Status

| Work | State |
|---|---|
| Scanner, ops word, OliveTin action | built; scanner run on all 3 hosts without installing it: geralt 12 s, yennefer 22 s, 0 read errors; ciri 6 s, but without root |
| Merge, findings, history | built; unit tests pass; sizes add up at every level |
| Page | checked in headless Chrome, both themes and phone width; growth checked with 2 real scans and a synthetic 40-day history |
| Deployment | done 2026-12-25 (user), §8; the dashboard header has a **Storage** button |
| Live totals | the 14:08 scan matches `zpool list` / `df` within 0.01 % on 3 pools, 2 root disks and yennefer's 3 data volumes |
| Failed host, live | **open:** covered by unit tests only |

## 8. Runbook

Run from the repo root on the Mac. ⚙️ changes a host.

**1. Hosts.** yennefer needs all of it: its reinstall lost the ops scripts, and
this also repairs its `updates` check.

```bash
⚙️ ssh lab-geralt 'mkdir -p /usr/local/lib/ops'
⚙️ ssh lab-yennefer 'mkdir -p /usr/local/lib/ops'
⚙️ scp scripts/ops/{storage-scan.sh,storage-scan.py,updates-report.sh} lab-geralt:/usr/local/lib/ops/
⚙️ scp scripts/ops/{storage-scan.sh,storage-scan.py,updates-report.sh} lab-yennefer:/usr/local/lib/ops/
⚙️ scp scripts/ops/ops-dispatch.sh lab-geralt:/usr/local/sbin/
⚙️ scp scripts/ops/ops-dispatch.sh lab-yennefer:/usr/local/sbin/
⚙️ scp scripts/ops/{storage-scan.sh,storage-scan.py,ops-dispatch.sh} lab-ciri:/tmp/
```

On ciri:

```bash
⚙️ sudo install -m 0755 /tmp/storage-scan.sh /tmp/storage-scan.py /usr/local/lib/ops/
⚙️ sudo install -m 0755 /tmp/ops-dispatch.sh /usr/local/sbin/ops-dispatch.sh
⚙️ echo 'ciri ALL=(root) NOPASSWD: /usr/local/sbin/ops-dispatch.sh storage-scan' | sudo tee /etc/sudoers.d/ops-storage-scan
⚙️ sudo chmod 440 /etc/sudoers.d/ops-storage-scan
sudo visudo -c
```

**2. OliveTin.** Don't copy `config.yaml` over the live one: the live file holds
the real password hash. Add the `storage-scan` action from the repo by hand.

```bash
⚙️ scp configs/ciri/homepage/olivetin/scripts/collect-storage.sh lab-ciri:/data/stacks/homepage/olivetin/scripts/
⚙️ ssh -t lab-ciri 'nano /data/stacks/homepage/olivetin/config.yaml'
⚙️ ssh lab-ciri 'cd /data/stacks/homepage && docker compose restart olivetin'
```

Run **Scan storage now** in OliveTin. Expect `ok` for all three hosts.

**3. Collector and page.** Only after a scan has succeeded, or the dashboard
shows the storage source as failing until one has.

```bash
⚙️ scp configs/ciri/homepage/dash/collector/dash/*.py lab-ciri:/data/stacks/homepage/dash/collector/dash/
⚙️ scp configs/ciri/homepage/compose.yaml lab-ciri:/data/stacks/homepage/
⚙️ scp configs/ciri/homepage/dash/web/{index.html,app.js,storage.html,storage.css,storage.js} lab-ciri:/data/stacks/homepage/dash/web/
⚙️ ssh lab-ciri 'cd /data/stacks/homepage && docker compose build dash-collector && docker compose up -d dash-collector'
ssh lab-ciri 'cd /data/stacks/homepage && docker compose exec dash-collector python -m dash check'
```

**4. Verify growth.** Open `dash.kaermorhen.fyi/storage.html`, press Scan now and
run the action again. Within about a minute the page updates and Growth shows
the change between the two scans.

**Rollback:** remove the OliveTin action, set the collector tag back to `0.1.1`,
and restore `sources.py`, `app.js` and `index.html`.

## 9. Decisions (user, 2026-12-25)

- Nightly scan, plus Scan now.
- List large files; small ones only count in their folder.
- Growth history from the first release.
