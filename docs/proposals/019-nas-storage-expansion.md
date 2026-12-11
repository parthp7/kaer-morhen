# Proposal 019 — 2 × 4 TB storage expansion: photos on two disks, media across three

**Status:** **DONE 2026-12-11** — phases 0–8 deployed and verified live
(burn-in 12-06; keep-awake, pool `meteorite`, movies + photos → A, TV → B,
manga + books → `steel`, monitoring/auto-repair, docs). Layout revised 12-09,
TV/movies swapped 12-10. **Cleanup due ≈2026-12-25:** destroy read-only
`steel/photos` (+ `@move-019` snapshots), remove `/mnt/backup/photos` on
yennefer, delete the TV copy on A (keep the empty `tv/` dir), drop Sonarr's
`/data` mount + guard, detach VM 150 `scsi4` (old manga zvol), delete
`/data/books`. Still open: §14 Q2 (photo library import route).
**Hosts:** geralt (drive A, `steel`), yennefer (drive B), ciri (VM 150 — every
consumer: Jellyfin, servarr, Immich, Suwayomi/Komga, Shelfmark/Kavita)

**Open items (user decisions, §14):**
- [x] Pool name on geralt: **`meteorite`** (2026-12-10)
- [ ] Photo library (≈300 G): where it lives today, and the import route into Immich
- [x] Old Seagate (2026-12-10): **leaves the lab** as portable storage at the
      phase 3 cutover; its fstab line, autoheal rule/unit/script and smartd line
      are removed from geralt. Not reformatted for ~2 weeks = informal rollback.
- [x] ciri depends on drive A to boot (2026-12-10): photos guard stays REQUIRED;
      one-shot emergency start `touch /run/vm150-degraded-ok && qm start 150`
      boots ciri with Immich + media stacks held down by their own guards (§8)
- [x] Layout (2026-12-09): photos 1 T reserved on A and B; manga + books on `steel`
- [x] Swap (2026-12-10): **movies on A, TV on B** — after the 020 quality gates
      (1080p default, no remuxes) movies are 113 G and TV, at 289 G and
      ≈1.3 G/episode, is the library that grows; it gets the bigger slot

---

## 1. Goals (user, 2026-12-09)

1. **Critical data on two disks.** Photos must survive any single drive
   failure. Guest backups already do (PBS on yennefer, guests on geralt's NVMe).
2. **Use the rest for libraries.** Jellyfin, Suwayomi and Shelfmark get
   everything that isn't reserved for photos.

Photos today ≈300 G (not yet on the lab — `steel/photos` holds 475 MB);
**1 T reserved** for them on both A and B.

## 2. Today vs target

| Data | Today | Target |
|---|---|---|
| Movies (113 G, after 020) | 1 TB **SMR** Seagate on USB, `/mnt/media`, **88 % full** on 2026-12-07 (798 G, before 020 removed the remuxes) — the lab's main source of unplanned outages ([storage.md](../storage.md) incidents 07-27 → 09-14) | **A** `meteorite/media` at the same `/mnt/media` |
| TV (289 G) | same Seagate | **B** `media-b` partition, NFS from yennefer |
| Photos | `steel/photos` (475 MB) + restic repo on yennefer's 1 TB disk | **A** `meteorite/photos` (1 T reserved) + restic repo on **B** `archive` partition (1 T) |
| Manga (2 G) | ciri zvol `scsi4`, 100 G on `silver` NVMe, `backup=0` | **`steel/manga`**, NFS from geralt |
| Books (4 MB) | inside ciri's `/data` (so inside every nightly PBS snapshot) | **`steel/books`**, NFS from geralt |
| Guest backups | PBS on yennefer's internal 1 TB (172 G) | unchanged |

### Capacity

| Disk | Raw | Reserved | Library space | Fill target |
|---|---|---|---|---|
| A — WD40EFZZ, geralt, ZFS | 3.64 TiB | photos 1 T | movies: **quota 2.2 T** | pool ≤ ~91 % at full quota |
| B — WD40EFZZ, yennefer, ext4 | 3.64 TiB | `archive` partition 1 T | TV: **≈2.6 TiB** partition | ext4, can run to ~95 % |
| `steel` — internal 1 TB, geralt, ZFS | 928 G | `steel/dump` (empty) | manga + books: **≈700 G** | ≤ 80 % |
| **Total library space** | | | **≈5.5 TiB** (vs 0.9 today) | |

"4 TB" is 3.64 TiB; ZFS needs headroom. The 6 TB back-of-envelope becomes ≈4.8
TiB on the two new drives plus ≈0.7 TiB of `steel`.

### Failure matrix

| Lost | Photos | Guests | Libraries |
|---|---|---|---|
| Drive A | restore from B (restic) | unaffected | movies gone (re-download) |
| Drive B | A still has originals; start a new repo | unaffected | TV gone (re-download) |
| `steel` | unaffected | unaffected (vzdump dir only) | manga + books gone (re-download) |
| yennefer's 1 TB | unaffected | PBS gone; guests still live on geralt; re-seed | unaffected |
| **The room** (fire, theft, surge) | **both copies gone** — B2 offsite (proposal 001 §5) is the fix, ≈$2/month at 300 G | PBS gone | — |

## 3. Hardware (bought 2026-11-28 → 12-04)

| | Drive A | Drive B |
|---|---|---|
| Model | WD Red Plus **WD40EFZZ-68CPAN0** (CMR, 5400 rpm, 128 MB, fw 81.00A81) | same |
| Serial | `<GERALT_HDD4T_SERIAL>` | `<YENNEFER_HDD4T_SERIAL>` |
| Dock | PiBOX single-bay, ASMedia **174c:225c**, uas, 5 Gbps | PiBOX single-bay, ASMedia **174c:1153**, uas, 5 Gbps |
| Node / port | geralt, usb 2-2 | yennefer, usb 2-2 (sole device on the SuperSpeed root hub) |
| By-id path | `/dev/disk/by-id/ata-WDC_WD40EFZZ-68CPAN0_<GERALT_HDD4T_SERIAL>` | `…_<YENNEFER_HDD4T_SERIAL>` |

Cost: drives ₹42,300 (PC Studio, ₹18.5k + GST each, 3-yr warranty), docks
2 × ₹1,189. Power: the revived Luminous 600VA (§12), not the BR1000G-IN.

**Never use the `usb-*` by-id path** — it carries the *dock's* serial and
changes if docks are swapped.

**Not a mirror.** A cross-node mirror isn't possible, and a same-node mirror
doesn't survive deletion, ransomware or the node dying. Primary on one node +
versioned restic copy on the other covers all three.

## 4. Phase 0 — burn-in (DONE 2026-12-05 → 06)

Both docks on the UPS, both drives in parallel.

| Step | Drive A | Drive B |
|---|---|---|
| SMART short + conveyance | pass (12-02) | pass (12-05) |
| `badblocks -b 4096 -wsv -t random` (4 TB write + read, ≈13.8 h) | **0 bad blocks** | **0 bad blocks** |
| SMART long (≈430 min) | Completed without error | Completed without error |
| Attrs 1, 5, 196–200 vs baseline | all 0 → 0 | all 0 → 0 |
| USB resets / I/O errors in dmesg | 0 | 0 |
| Peak temperature (fanless dock) | 43 °C | 42 °C |

Sustained ≈190–220 MB/s at the outer edge. Wear: ≈24 power-on hours, 8 TB moved.

## 5. Phase 1 — dock spin-down: keep both drives spinning

### Finding

The docks spin the drive down after **≈2.5–6.5 min** without host commands,
whatever Linux or the drive is set to.

Ruled out on both nodes (read-only, 2026-12-06): USB runtime PM
(`power/control=on`, never suspended), SCSI runtime PM and
`manage_*_start_stop` (all 0), `hdparm.conf`/`hd-idle` (none), smartd (`-n
standby,q`), drive APM/AAM (unsupported on the WD40EFZZ), WD idle3 parking
(Load_Cycle tracks Start_Stop 1:1).

Test, 2026-12-06 23:27 → 12-07 00:22: keep-awake loops stopped; drive B given
`hdparm -S 0`, drive A left as control; `hdparm -C` polled ≈ every 60 s.

| Window | Poll gap | A (control) | B (`-S 0`) |
|---|---|---|---|
| 23:28 → 00:16 | ≤ 2.4 min | active | active |
| 00:16 → 00:22 (Mac asleep 00:17–00:22, `pmset -g log`) | 6.6 min | **standby** | **standby** |

- `-S 0` changed nothing → **bridge firmware**, on both chip revisions.
- Timer **> 2.4 min, ≤ 6.6 min**; matches drive A's conveyance test stalling on 12-02.
- Any command resets it, even CHECK POWER MODE, which doesn't wake a sleeping drive.

### Decision: both drives always spinning

Both now serve libraries over NFS to ciri. A sleeping library disk spins up
dozens of times a day, each a ≈10 s stall an NFS client sees as a hung server —
the kind of stall behind the [09-14 client hang](../storage.md#incident-2026-09-14--mntmedia-hung-on-ciri-with-the-disk-and-the-server-healthy).
NAS drives are built for 24/7; hard-drive wear is hours and start/stop cycles,
not bytes. Cost ≈3.3 W per drive. (The earlier "let B sleep" plan assumed B was
backup-only.)

Reflashing the ASMedia firmware was rejected: unofficial Windows MPTool from
an untrusted source, brick risk.

### Deliverable

[`scripts/hardware/disk-keepawake.sh`](../../scripts/hardware/disk-keepawake.sh) +
`disk-keepawake@.service`: a 4 KiB O_DIRECT read every 60 s — the method that
held both drives awake through ≈24 h of burn-in. A loop, not a timer: systemd's
AccuracySec slack would eat most of the margin against a 2.5 min timer.

```bash
# on geralt (A) and yennefer (B), as root
install -m 0755 scripts/hardware/disk-keepawake.sh       /usr/local/bin/
install -m 0644 scripts/hardware/disk-keepawake@.service /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now disk-keepawake@<GERALT_HDD4T_SERIAL>.service    # geralt
systemctl enable --now disk-keepawake@<YENNEFER_HDD4T_SERIAL>.service  # yennefer
```

Verify (read-only, ≥ 10 min in, nothing else touching the disk): `hdparm -C`
says `active/idle`, and SMART 4 (Start_Stop_Count) doesn't move across an hour.
Can be deployed now; nothing depends on it except "don't sleep".

## 6. Phase 2 — pool on drive A (geralt)

```bash
D=/dev/disk/by-id/ata-WDC_WD40EFZZ-68CPAN0_<GERALT_HDD4T_SERIAL>
wipefs -a "$D"                                    # DESTRUCTIVE — blank after badblocks anyway
zpool create -o ashift=12 \
  -O compression=lz4 -O atime=off -O xattr=sa -O acltype=posixacl \
  -O mountpoint=/meteorite \
  meteorite "$D"
zfs create -o recordsize=1M -o reservation=1T meteorite/photos      # guaranteed, incl. snapshots
zfs create -o recordsize=1M -o quota=2.2T -o mountpoint=none meteorite/media  # mountpoint set at cutover
```

`reservation` makes the 1 T real: media can never eat into it. `quota` caps movies
so the pool tops out ≈91 % — acceptable for write-once large files.
Name: steel and silver are Geralt's swords; `meteorite` is the third ore (§14 Q1).

**USB + ZFS failure mode, stated up front.** On a dock drop, ext4 errors and
gets remounted (proposal 004's `media-autoheal`); ZFS **suspends** the pool and
blocks I/O until the disk is back and `zpool clear meteorite` runs. Safer for
data, worse for availability. The old drops came from an SMR drive on a bad
link; neither applies to a CMR drive on a dock that did ≈24 h of full-speed
I/O with zero resets. Phase 8 added the counterpart: `meteorite-autoclear` (udev) clears or
imports the pool when this drive reappears; `media-link-health` counts drops.

Boot: if the dock is off at boot the pool isn't imported, `/mnt/media` stays an
empty directory, and the export's `mountpoint` option refuses to serve it.

## 7. Phase 3 — all media: Seagate → `meteorite/media`

One cutover, everything (movies **and** TV) to A first; TV moves to B in
phase 6 with Sonarr's own mover. ciri sees **no change**: same `/mnt/media`,
same export line, same `fsid=101`, same uid/gid 13000.

1. **Bulk copy, live** (≈400 G after 020, ≈1–1.5 h; then a second live pass
   with `--delete` so the cutover delta is seconds — Radarr imported ≈63 G
   during the first). Hardlinks are the library
   ([016 §2](016-maintainerr.md)) — `-H` is mandatory:
   ```bash
   zfs set mountpoint=/meteorite/media-staging meteorite/media
   rsync -aHAX --info=progress2 /mnt/media/ /meteorite/media-staging/
   ```
2. **Cutover** (≈15 min):
   - ciri: stop `servarr` and `jellyfin`, then `umount /mnt/media` — client
     first; the 09-14 hang was a client stuck across a server-side change.
   - geralt: final `rsync -aHAX --delete`, `exportfs -u`, `umount /mnt/media`,
     comment the `LABEL=media` fstab line, disable `99-media-autoheal.rules`,
     `zfs set mountpoint=/mnt/media meteorite/media`, `exportfs -ra`.
   - ciri: `mount /mnt/media`, start stacks, play something, run one import.
3. **Verify**: `find … -type f -links +1 | wc -l` equal on old and new; `du`
   within a few GB; Jellyfin scan finds no missing items.
4. Seagate is unplugged and leaves the lab (§14 Q3). Removed from geralt in
   the same window: fstab line, `99-media-autoheal.rules`,
   `media-autoheal.service`, `/usr/local/sbin/media-autoheal.sh`, its smartd
   line (replaced by drive A's). `media-export-health.sh` now expects `zfs`.
   The disk is not reformatted for ~2 weeks — that is the rollback.

## 8. Phase 4 — photos: `steel/photos` → `meteorite/photos`

Move now, at 475 MB, not after the 300 G import.

1. Stop Immich on ciri.
2. `zfs snapshot steel/photos@move && zfs send steel/photos@move | zfs recv -F meteorite/photos`
   then re-apply `reservation=1T` if `recv -F` reset it.
3. Repoint the cluster directory mapping `photos` (today
   `node=geralt,path=/steel/photos`, used by VM 150 as `virtiofs0: dirid=photos`)
   to `/meteorite/photos`; check `vm150-require-virtiofs.sh` for a hard-coded
   path. Restart VM 150 so virtiofsd re-resolves the directory (the
   [07-27 incident](../storage.md#incident-2026-07-27--28--virtiofs-served-the-wrong-filesystem)
   is what happens if it doesn't). Start Immich; open a known photo.

   **ciri now depends on drive A to boot** (user, 2026-12-10). The hook keeps
   photos REQUIRED, with a one-shot emergency/debug override:
   `touch /run/vm150-degraded-ok && qm start 150`. The hook consumes the flag,
   creates the share dir empty, and ciri boots; Immich is held down by a new
   bind guard on `<photos>/library` (`create_host_path: false`), the media
   stacks by their existing guards. Recovery = pool back + cold restart.
4. `restic-photos.sh` hard-codes `SOURCE="/steel/photos"`: make it read
   `SOURCE` from `/etc/restic-photos.env` (default unchanged), redeploy, set
   `SOURCE=/meteorite/photos`. Run once, check the snapshot.
5. Local snapshots on `meteorite/photos` (sanoid: hourly 24, daily 30,
   monthly 6) — undo history on the same disk, **not** a backup.
6. `zfs destroy -r steel/photos` only after a restic snapshot of the new path exists.
7. Then the ≈300 G import (§14 Q2).

## 9. Phase 5 — drive B on yennefer: backup partition + TV share

yennefer stays ZFS-free by design (8 GB RAM; [storage.md](../storage.md)).
Two partitions, so a full TV library can never stop the photo backup:

```bash
D=/dev/disk/by-id/ata-WDC_WD40EFZZ-68CPAN0_<YENNEFER_HDD4T_SERIAL>
sgdisk -Z -n1:0:+1T -t1:8300 -c1:archive -n2:0:0 -t2:8300 -c2:media-b "$D"
# lazy_*_init=0: initialise inode tables now, not as hours of background I/O
mkfs.ext4 -L archive -m 1 -E lazy_itable_init=0,lazy_journal_init=0 "${D}-part1"
mkfs.ext4 -L media-b -m 0 -T largefile -E lazy_itable_init=0,lazy_journal_init=0 "${D}-part2"
mkdir -p /mnt/archive /mnt/media-b
cat >> /etc/fstab <<'EOF'
LABEL=archive /mnt/archive ext4 defaults,noatime,nofail,x-systemd.device-timeout=30s 0 2
LABEL=media-b /mnt/media-b ext4 defaults,noatime,nofail,x-systemd.device-timeout=30s 0 2
EOF
udevadm settle     # sgdisk re-reads the table itself; yennefer has no partprobe
systemctl daemon-reload && mount -a
mkdir -p /mnt/media-b/downloads/complete /mnt/media-b/library/tv
chown -R 13000:13000 /mnt/media-b/downloads /mnt/media-b/library
chmod 2775 /mnt/media-b/downloads /mnt/media-b/library
```

Done 2026-12-10: `archive` 1024 GiB (997 G free), `media-b` 2.6 TiB (2.7 T
free, 2.77 M inodes), both mounted from fstab.

`-m 0` on media-b: no root-reserved blocks on a pure data partition (+≈130 G).
`-T largefile`: fewer inodes for a partition of multi-GB files.

**Photo backup** — move the repo to `archive`: `rsync -a /mnt/backup/photos/
/mnt/archive/restic-photos/`, set `RESTIC_REPOSITORY` in
`/etc/restic-photos.env` on geralt, run one backup + `restic check`, then
remove the old copy. PBS stays on the internal 1 TB disk.

**TV share** — NFS server on yennefer, mirroring geralt's export:

```
# /etc/exports on yennefer
/mnt/media-b <CIRI_IP>(rw,sync,no_subtree_check,all_squash,anonuid=13000,anongid=13000,mountpoint,fsid=102)
```

`<CIRI_IP>` here is ciri's **LAN** address: the 10.77 storage bridge exists
only inside geralt, so yennefer ↔ ciri runs over the LAN.

`nfs-kernel-server` with 8 threads (low concurrency: one Jellyfin stream or a
Sonarr import at a time; 8 GB RAM), mirroring geralt's
`/etc/nfs.conf.d/kaermorhen.conf` (v4.2 only, bound to one address):

```ini
[nfsd]
host=<YENNEFER_IP>
vers3=n
vers4=y
vers4.0=n
vers4.1=n
vers4.2=y
threads=8
```

On ciri, the same options as `/mnt/media`'s:

```
<YENNEFER_IP>:/mnt/media-b  /mnt/media-b  nfs4  vers=4.2,hard,noatime,timeo=150,retrans=3,_netdev,nofail,x-systemd.automount,x-systemd.mount-timeout=30  0 0
```

Done + verified 2026-12-11: export live (`fsid=102`, `mountpoint`), nfsd on
`<YENNEFER_IP>:2049` only, v4.2 only, 8 threads; ciri mounts it (1 MiB
rsize/wsize) and an O_DIRECT read of a TV file runs at 104 MB/s (gigabit).

**Autoheal for B** — it's ext4 on USB, so the proposal 004 pattern applies:
generalise `media-autoheal` to take the label as a parameter and install it
on yennefer for `LABEL=media-b`.

**Availability trade-off, accepted:** TV is down whenever yennefer is.
Rebooting yennefer already takes the LAN down (switch on its USB), so this
adds little. Bandwidth is not a concern — a 1080p episode is ≈5–15 Mb/s.

## 10. Phase 6 — TV to B, movies stay on A

### The hardlink rule

A download and its library entry are **one file** (hardlink) only when both
are on the same filesystem. So each *arr gets one disk, and its qBittorrent
category saves to that disk:

| App | Root folder | qBit category save path | Disk |
|---|---|---|---|
| Radarr | `/data/library/movies` (unchanged) | `/data/downloads/complete/<movie category>` (unchanged) | A |
| Sonarr | **`/data-b/library/tv`** | **`/data-b/downloads/complete/<tv category>`** | B |

mergerfs pooling was rejected: hardlinks fail between branches, and the
branches would be on two hosts.

### Container mounts (ciri)

Every container that touches TV sees B at the **same path** (`/data-b`),
so no Remote Path Mappings are needed:

| Stack / service | Add |
|---|---|
| servarr / qbittorrent | `/mnt/media-b/downloads:/data-b/downloads` |
| servarr / sonarr | `/mnt/media-b:/data-b` (keep `/mnt/media:/data` until the move is done) |
| servarr / bazarr | `/mnt/media-b:/data-b` |
| jellyfin | `/mnt/media-b/library/tv` **nested over `/media/tv`** (read-only) — the Shows library keeps its path, so no library edit and watch history is untouched. The empty `tv/` dir on A must stay (it is the nested mountpoint) |
| both | a missing-mount guard for `/mnt/media-b`, same pattern as `/media-guard` (`x-media-b-guard`) |

qBittorrent adds torrents in **Manual** mode today (default save path, empty
category paths), so category save paths do nothing. The switch sets the
default torrent management mode to **Automatic** and gives both categories an
explicit path: `radarr` → `/data/downloads/complete` (unchanged location),
`tv-sonarr` → `/data-b/downloads/complete`. Existing torrents stay Manual and
are not moved.

`/mnt/torrents/incomplete` (NVMe scratch) stays the download target for both;
move-on-completion to B is one sequential write over NFS.

### The move

**Pre-seed (done 2026-12-10, live, nothing stopped).** geralt and yennefer have
no root SSH trust, so the copy borrows the Mac's key via agent forwarding
(nothing stored on either node):

```bash
ssh -A lab-geralt; tmux new -s tv-seed
rsync -aHAX --numeric-ids --info=progress2 \
  /meteorite/media-staging/library/tv/ root@<YENNEFER_IP>:/mnt/media-b/library/tv/
```

≈290 G at 110 MB/s (gigabit line rate), ≈45 min. Read from the `meteorite`
copy, not the SMR Seagate.

**Switch** (after phase 3 cutover and the NFS export):

1. qBit: point the TV category at `/data-b/downloads/complete/<tv category>`
   (new downloads only).
2. Stop Sonarr; final `rsync -aHAX --delete` of `/mnt/media/library/tv/` to B
   (minutes). Sonarr: add root folder `/data-b/library/tv`; Series Editor →
   select all → change root folder, **move files: no** (the files are already
   there). Start Sonarr; spot-check a few series show files present.
3. Episodes still seeding keep their download twin on A until the 016 seeding
   limit (ratio 2.0 / 14 days) removes it — a temporary double, then it clears
   itself.
4. Jellyfin: no library change (nested bind keeps `/media/tv`); recreate the
   container, rescan Shows, confirm no items went missing.
6. After ~2 weeks: delete the TV copy on A (`/mnt/media/library/tv/*`, keep
   the empty dir).
5. Remove `/mnt/media:/data` from Sonarr once it reports no series on A.

## 11. Phase 7 — manga + books to `steel`

| | Today | After |
|---|---|---|
| Manga (2 G; Suwayomi writes, Komga reads) | zvol `scsi4` (100 G, `silver`, `backup=0`), `LABEL=manga` → `/mnt/manga` | `steel/manga` over NFS, **same `/mnt/manga`** — manga compose unchanged (its `x-manga-library` guard binds `/mnt/manga/library`) |
| Books (3.9 M; Shelfmark writes, Kavita reads) | `/data/books` on ciri's `/data` (in nightly PBS) | `steel/books` over NFS at `/mnt/books`, files under `library/`; books + book-sources bind `/mnt/books/library` (guarded) |

Every writer/reader is uid 13000, so the exports squash to 13000 like
`/mnt/media`, over the storage bridge, with the `mountpoint` guard. SQLite
databases (Komga, Kavita, Suwayomi, Shelfmark) stay in each stack's local
config dir on ciri — SQLite over NFS is a corruption risk.

**Backup (user, 2026-12-11):** books are hand-curated, so they join the restic
job on geralt — `BOOKS_SOURCE=/steel/books`, a second snapshot tagged `books`
in the same repo on drive B. Manga stays un-backed-up (re-downloadable).

### Runbook (outage: manga, books, book-sources stacks only, ≈10 min)

1. geralt — datasets + exports:
   ```bash
   zfs create -o recordsize=1M steel/manga
   zfs create steel/books
   mkdir /steel/manga/library /steel/books/library
   chown 13000:13000 /steel/manga/library /steel/books/library
   cat >> /etc/exports <<'EOF'
   /steel/manga <STORAGE_PREFIX>.150(rw,sync,no_subtree_check,all_squash,anonuid=13000,anongid=13000,mountpoint,fsid=103)
   /steel/books <STORAGE_PREFIX>.150(rw,sync,no_subtree_check,all_squash,anonuid=13000,anongid=13000,mountpoint,fsid=104)
   EOF
   exportfs -ra
   ```
2. ciri — stop the three stacks; mount the new exports on temporary paths and
   copy (`-rlt`: all_squash makes every file 13000 anyway, so no chown):
   ```bash
   sudo mkdir -p /mnt/manga-new /mnt/books
   sudo mount -t nfs4 -o vers=4.2 <STORAGE_PREFIX>.21:/steel/manga /mnt/manga-new
   sudo mount -t nfs4 -o vers=4.2 <STORAGE_PREFIX>.21:/steel/books /mnt/books
   sudo rsync -rlt --info=progress2 /mnt/manga/library/ /mnt/manga-new/library/
   sudo rsync -rlt --info=progress2 /data/books/ /mnt/books/library/
   ```
3. ciri — swap fstab: `LABEL=manga …` → commented; add two NFS lines with
   `/mnt/media`'s options; unmount zvol + temp mounts; `daemon-reload`,
   restart `remote-fs.target`.
4. Deploy books + book-sources compose; start all three stacks.
5. geralt — `BOOKS_SOURCE=/steel/books` in `/etc/restic-photos.env`, install
   the updated `restic-photos.sh`, run once.
6. Verify: Komga chapter opens, Kavita/Readest book opens, a Suwayomi test
   chapter lands on `steel`, restic has a `books` snapshot.
7. ≈2 weeks later: `qm set 150 --delete scsi4` (→ unused disk, then remove)
   frees 100 G on `silver`; delete `/data/books`.

## 12. Phase 8 — monitoring, power, docs

**smartd** — explicit lines (DEVICESCAN may probe USB as plain SCSI), then
`systemctl restart smartd`: drive A done at the phase 3 cutover (replaced the
Seagate line); drive B gets the same line before `DEVICESCAN` on yennefer:
`/dev/disk/by-id/ata-…_<SERIAL> -d sat -a -n standby,q -W 4,45,50 -s (S/../.././03|L/../01/./04) -m <nomailer> -M exec /usr/local/bin/smartd-ntfy.sh`.

**Link health** — `media-link-health.sh` unchanged; per node via
`/etc/default/media-link-health`: `MEDIA_LABEL=meteorite` (geralt) /
`MEDIA_LABEL=media-b` (yennefer), both `MIN_SECTORS_KB=512`. The docks run the
`uas` driver, whose normal `max_sectors_kb` is 512 (the Seagate's
usb-storage sat at 1024; the USB 2.0 fallback signature is 120). Dry run
2026-12-11: both 5000M on port 2-2, 0 drops in 24 h. (Found not deployed on
geralt despite its README — deployed fresh for both drives here.)

**Export health** — `media-export-health.sh` (expects zfs since phase 3) gets
`/etc/default/media-export-health` on yennefer: `MEDIA_DIR=/mnt/media-b`,
`MEDIA_FSTYPE=ext4`, `NFS_BIND_IP=<YENNEFER_IP>`.

**Mount health (ciri)** — `media-mount-health@.service/.timer` template, one
instance per share with `/etc/media-mount-health/<name>.env`
(`MEDIA_DIR`, `MIN_GIB`, `KUMA_URL_FILE`): `media-b` (MIN_GIB 2000),
`manga` and `books` (MIN_GIB 100 — they share `steel`'s free space; ciri's root
is 61 G). Each share gets a `library/.mount-health` byte-read sentinel. The
template bakes in `TimeoutStartSec=60` and the OnCalendar + `AccuracySec=1s`
drift fix.

**Autoheal for B** — `media-autoheal.sh` generalised (`MEDIA_DIR`,
`MEDIA_LABEL` → mount unit via `systemd-escape`, host name in alerts);
yennefer: `/etc/default/media-autoheal` + `99-media-b-autoheal.rules`. The
Seagate's `99-media-autoheal.rules` is deleted from the repo.

**ZFS auto-recovery for A** — `meteorite-autoclear.sh` + `.service` +
`99-meteorite-autoclear.rules` (matches `ID_FS_TYPE=zfs_member`,
`ID_FS_LABEL=meteorite`, so no serial in the rule). On the pool's partition
reappearing: not imported → `zpool import` + "cold-restart ciri" alert;
SUSPENDED/DEGRADED → `zpool clear`, wait for ONLINE, `exportfs -ra`; healthy
→ no-op. Ordered `After=zfs-import.target` so boot coldplug never races the
normal import. Proxmox's monthly scrub covers `meteorite` and `steel`.

**Beszel** — `EXTRA_FILESYSTEMS`: geralt
`/silver__silver-zfs,/steel__steel-zfs,/mnt/media__movies-a,/meteorite/photos__photos-a`;
yennefer `/mnt/backup__pbs-backup,/mnt/media-b__tv-b,/mnt/archive__archive-b`.

**Kuma** — six new push monitors: drive A link, drive B link (600 s), drive B
export (60 s), ciri media-b / manga / books mounts (600 s).

**Power** — both docks on the revived **Luminous Pro 600VA** (new Exide 12 V
battery, 12-05; pull-the-mains test passed). Load ≈15–20 W, ≈50 W at a joint
spin-up. Laptops ride their own batteries; the switch stays on yennefer's USB
until the third socket is usable (a short single-socket extension lead). No
USB/NUT signal: an outage longer than the battery drops the docks abruptly —
ZFS suspends without corruption, ext4 journals, restic repos are crash-safe.

**Docs** — storage.md as-built (both nodes), hardware-inventory (drives,
docks, Seagate status), backups.md (repo path), the ciri stack READMEs touched
in phases 6–7, proposal 007 status (done in this branch).

## 13. Risks

| Risk | Mitigation |
|---|---|
| Dock drop on A → pool suspended, NFS hangs | CMR + new dock (0 resets in ≈24 h burn-in); auto `zpool clear` on re-add; drop counter alerts |
| Dock drop on B → ext4 errors | Generalised `media-autoheal` on yennefer |
| Dock adapter dies (reviews flag it) | Spare 12 V ≥ 2 A adapter on the shelf |
| TV down when yennefer is | Accepted — yennefer down already means LAN down |
| Sonarr's move or a mis-set category breaks hardlinks → double space | Per-disk categories set **before** the move; spot-check `stat -c %h` on new imports |
| Both photo copies in one room | B2 offsite — proposal 001 §5, still pending |
| Movie quota (2.2 T) or B fills | Maintainerr ([016](016-maintainerr.md)) + seeding limits; Beszel disk alerts |

## 14. Decisions needed (user)

1. ~~**Pool name.**~~ **`meteorite`** — decided 2026-12-10 (generic `bulk`/`tank` offered, declined).
2. **Photo library (≈300 G).** Where is it today (phone, iCloud, Google
   Photos, a disk?), and should it go in through the Immich app, `immich-go`,
   or a Takeout import? Sets phase 4 step 7.
3. ~~**Old Seagate**~~ — leaves the lab as portable storage (2026-12-10).
