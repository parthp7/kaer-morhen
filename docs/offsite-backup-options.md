# Offsite backup: options evaluated

Reference notes from 2026-12-10. **Nothing here is built or decided.** This
is research for the offsite leg in [backups.md](backups.md) "Next phase"
(proposal 001 §5). Prices are 2026 list prices, mostly from third-party
trackers. Check them again on the vendor pages before buying.

What has to go offsite:

- **PBS datastore** `vault` (LXC 200 on yennefer, `/mnt/backup/pbs`).
- **Photos restic repo** (`yennefer:/mnt/archive/restic-photos`). About 300 G
  of photos now, up to 1 T over time.

## Sizing

### PBS growth (from PBS's daily garbage-collection logs)

yennefer's PVE storage history only starts on 2026-11-16, because the
history was lost in the SSD-replacement reinstall. The GC logs inside LXC 200
go back to day one, so the numbers come from there.

| Date | Used on disk | Logical data | Notes |
|---|---|---|---|
| 2026-07-10 | 0.5 GiB | — | datastore created |
| 2026-08-07 | 40 GiB | 1.25 TiB | build-out |
| 2026-09-04 | 129 GiB | 1.89 TiB | Immich and more guests |
| 2026-09-25 | 150 GiB | 2.23 TiB | growth flattens from here |
| 2026-10-30 | 132 GiB | 2.49 TiB | |
| 2026-11-06 | 162 GiB | 2.69 TiB | a one-off jump of about 30 GiB |
| 2026-12-10 | **168 GiB** | 2.77 TiB | |

- Steady state since late September: about **+7 GiB/month**, with an
  occasional jump when a new guest is added. Deduplication is about 17×.
- Expected size: about **200–250 GiB** by late 2027.

How to collect it again: run `grep -E "On-Disk usage|Original data usage"`
over the GC task logs in `/var/log/proxmox-backup/tasks/` inside LXC 200.
Do the filtering on the Mac side.

### Total offsite need

| | Now | ~1 year | Long term |
|---|---|---|---|
| PBS | 168 GiB | ~230 GiB | ~250–300 GiB |
| Photos | ~300 GB | ~500 GB | 1 TB |
| **Total** | **~470 GB** | **~730 GB** | **~1.3 TB** |

## Cost

Monthly, for the sizes above.

| Provider | ~0.5 TB | ~1.3 TB | Notes |
|---|---|---|---|
| **Hetzner Storage Box BX11** (1 TB flat) | **€3.20** | €6.40 (2× BX11) | Price excludes VAT; non-EU customers pay no VAT. Unlimited traffic. SFTP/rsync/borg/restic/rclone access, **no S3** |
| Hetzner BX21 (5 TB flat) | €10.90 | €10.90 | Only worth it past ~2 TB |
| Backblaze B2 ($6.95/TB) | ~$3.30 | ~$9 | Rose from $6 on 2026-05-01. Billed for exactly what you store. Downloads free up to 3× what you store |
| IDrive e2 ($6/TB) | $6 (1 TB minimum) | ~$8 | No API fees |
| Wasabi ($7.99/TB) | $7.99 (1 TB minimum) | ~$10.40 | Every object is billed for at least 90 days. Bad fit, because PBS GC deletes chunks every day |
| Cloudflare R2 ($15/TB) | ~$7 | ~$20 | Too expensive at this size |
| AWS Glacier Deep Archive (~$1/TB) | — | ~$1.30 | Every object is billed for at least 180 days. Restores take 12–48 h and cost about $90/TB in download fees. Fits only as a never-touch photos copy |

B2 is cheaper than a BX11 only while the total stays under about 460 GB,
and photos alone are already 300 GB.

## Privacy

- **The PBS backups have no client-side encryption** (checked 2026-12-10:
  there is no `encryption-key` for `pbs-vault` in `storage.cfg` on either
  node, and no key file under `/etc/pve/priv/storage/`). The chunks hold
  plaintext guest disks: Vaultwarden's DB, Sure, n8n credentials, and the
  `.env` files on ciri. **Never upload them as they are.**
  - Option A: an **rclone crypt** remote wrapped around the offsite target.
    It covers every existing snapshot, and PBS stays untouched.
  - Option B: a PBS encryption key on the PVE storage. It only protects new
    backups, so old snapshots stay plaintext until prune ages them out.
    Encrypted chunks also don't dedupe against the old ones, so used space
    roughly doubles for a while.
  - Either way, the key or password goes in Vaultwarden **and** in a copy
    kept outside the lab. Without it, the offsite copy can't be decrypted.
- The **restic photo repo is already encrypted**. Its password lives in
  `/etc/restic-photos.pass` and in the password manager.
- Once the data is encrypted on our side, the provider sees only file sizes,
  timestamps, the source IP and billing details. Jurisdiction then matters
  only a little:
  - Hetzner is a German company and falls under EU privacy law (GDPR).
  - B2, IDrive and AWS are US companies. US authorities can compel access
    (CLOUD Act) even when the data sits in an EU region.
  - Hetzner may ask new non-EU customers for ID at signup.

## Reliability

| | Hetzner Storage Box | Backblaze B2 | AWS Glacier Deep Archive |
|---|---|---|---|
| How data is stored | **One host**, RAID across its disks, **not mirrored to other servers** (stated in Hetzner's docs) | Erasure-coded across ~20 drives in one region (11 nines durability claimed) | Copies across 3 or more availability zones |
| Survives a host or site loss | No | Mostly | Yes |
| Protection if yennefer is compromised | Snapshots live on the box and use its space. They're managed from the Hetzner console/API, not over SFTP. A BX11 keeps up to 10 | Object Lock, plus app keys without delete rights | Object Lock |
| Restore | Free | Free up to 3× what you store | Slow and expensive |

How to judge these:

- The cloud copy is the **third** copy: the live data on the lab, then the
  copy on yennefer (PBS disk and drive B's `archive`), then offsite. A
  single-host provider loses data only if its host fails at the same time as
  the house. That's acceptable for a third copy.
- The bigger real risks, in order:
  1. **Uploading plaintext.** See Privacy above.
  2. **A compromised yennefer wiping the offsite copy.** `rclone sync`
     copies deletions too. The fix: use a restricted sub-account limited to
     one directory, and keep provider-side snapshots or Object Lock that the
     sync credentials can't delete.
  3. **A sync that silently stops.** It needs an Uptime Kuma push monitor
     (dead-man style) and a restore test every few months.

## Where this landed (2026-12-10)

These were recommendations only; nothing was chosen.

- **Cheapest that still works: Hetzner Storage Box BX11** (~€3.20/month,
  ~₹330). Add a second BX11 when the total passes about 1 TB.
  - PBS: run `rclone sync` of the datastore through an rclone crypt remote,
    after the daily GC window.
  - Photos: run `restic copy` to a second repo over SFTP. Initialise it with
    `--copy-chunker-params`, as already planned in
    [scripts/backup/README.md](../scripts/backup/README.md).
  - Turn on daily Storage Box snapshots (keep ~7) and use a sub-account
    restricted to one directory.
  - Expect the first upload of ~470 GB to take days.
- **Optional, photos only:** Glacier Deep Archive as a never-touch fourth
  copy, at about $1/month per TB. It removes the single-host risk for the
  one dataset that can't be replaced.
- **To pay for more reliability:** Backblaze B2 costs about 2× as much
  (roughly ₹300/month more at full size). It gives erasure coding and Object
  Lock. Probably not needed for a third copy if the safeguards above are in
  place.
- Before writing a proposal, check the prices again and confirm the PBS
  encryption state.

## Sources

- Hetzner Storage Box: [docs, general](https://docs.hetzner.com/storage/storage-box/general),
  [which storage is right for me](https://docs.hetzner.com/storage/general/which-storage-is-right-for-me/),
  [BX11 price](https://www.whtop.com/plans/hetzner.com/128269),
  [BX21 page](https://www.hetzner.com/storage/storage-box/bx21?country=ot)
- Backblaze B2: [pricing explained](https://upstash.com/blog/backblaze-b2-pricing-explained-2026),
  [durability](https://www.backblaze.com/blog/cloud-storage-durability/),
  [Object Lock](https://www.backblaze.com/blog/what-it-teams-get-wrong-about-immutable-backups-and-object-lock/)
- IDrive e2: [pricing](https://www.idrive.com/s3-storage-e2/pricing)
- Wasabi and others: [privates3 comparison](https://privates3.com/alternatives/wasabi/),
  [techplained](https://www.techplained.com/cheapest-object-storage-2026)
- AWS Glacier: [pricing](https://aws.amazon.com/s3/glacier/pricing/)
