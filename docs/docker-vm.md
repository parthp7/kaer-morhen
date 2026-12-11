# Docker VM — ciri

As-built runbook for VM **150 (`ciri`)** on geralt, implemented 2026-07-11.
The application-hosting VM from [Proposal 001 §3](proposals/001-initial-infrastructure-plan.md):
all consumer-facing compose stacks (sure, memos, paperless-ngx, Jellyfin, …)
live here. Base VM + Docker only — app stacks are follow-up work.

**Naming**: per [network.md](network.md)'s convention — functional names
for LXCs, lore names for VMs and PVE nodes. This VM is `ciri` — the person
the saga is actually about, running on `geralt`, her guardian. VM name =
guest hostname = login user = `ciri`.

## Architecture

| Piece | Value |
|---|---|
| VM | **150** on **geralt**, `.150`, name/hostname/user `ciri` |
| OS | Ubuntu Server **26.04 LTS** (Resolute) cloud image, cloud-init provisioned |
| Machine | **q35 + OVMF**, Secure Boot off (`pre-enrolled-keys=0`) — GPU passthrough later is a `qm set --hostpci0`, not a rebuild; no MOK dance for future NVIDIA DKMS |
| Resources | 6 vCPU (`cpu: host`), **24576 MB fixed** (`balloon: 0`) — provisioned at 8192 MB, raised to 10240, then to 24576 on 2026-07-31 for the AI stack's MoE tier ([proposals/002](proposals/002-local-ai-stack.md)); live value verified 2026-07-31 |
| Disks | **scsi0 64 G = OS**; **scsi1 128 G = `/data`** (Docker + app data, grown from 64 G 2026-08-24); **scsi2 64 G = `/mnt/ai-models`** (`backup=0`, 2026-07-31); **scsi3 100 G = `/mnt/torrents`** (`backup=0`, 2026-08-23) — all sparse zvols on `silver-guests`, `discard=on,iothread=1,ssd=1`, virtio-scsi-single; see "Storage layout" |
| Docker config | `data-root: /data/docker`; `local` log driver capped **100 MB × 5 files per container** (`/etc/docker/daemon.json`); containerd `root = /data/containerd` (`/etc/containerd/config.toml`) — image layers live *there*, not in data-root (containerd image store, see gotchas) |
| Network | **net0** virtio on `vmbr0`, static `<LAN_PREFIX>.150/24` via cloud-init, DNS `.101`/`.201` (the Pi-holes), search `kaermorhen.internal` (renamed from `….home.arpa` 2026-07-12 — see [dns.md](dns.md) gotchas). **net1** virtio on `vmbr1` → `eth1`, `<STORAGE_PREFIX>.150/24`, **no gateway** — NFS to geralt only, added 2026-08-23 ([proposal 005](proposals/005-nfs-media-share.md), [network.md](network.md)) |
| Login | user `ciri`, SSH-key only (keys inherited from geralt's `/root/.ssh/authorized_keys`); no password unless set via `sudo passwd ciri` |
| Docker | Engine **29.7.2** + Compose **v5.5.0** from Docker's official apt repo; `ciri` in the `docker` group. (Provisioned on 29.6.1 / v5.3.1; upgraded by the maintenance pass — the registry in [maintenance.md](maintenance.md) is the authority for current versions) |
| Monitoring | Beszel agent (binary, `beszel-agent.service`) → hub on `.204`; per-container Docker stats on the same dashboard. **Auto-update timer disabled** (house policy). Watches `/` + four labelled extra filesystems — see runbook step 6 |
| Backups | picked up automatically by geralt's nightly 04:00 `--all 1` PBS job; `qemu-guest-agent` gives `fs-freeze` consistent snapshots |
| GPU | **GTX 1060 passed through 2026-07-16** (`hostpci0: 0000:01:00,pcie=1`, driver + container toolkit in guest) — see [gpu-passthrough.md](gpu-passthrough.md) |

**Memory sizing**: geralt has **32 GB** since 2026-07-31
([hardware-inventory.md](hardware-inventory.md)). As-built budget (executed
2026-07-31, verified live: host shows ~3.4 G available): **24 G ciri** + 2 G
ARC cap + 1.5 G LXC caps (real use ~0.2 G) + ~1.5 G PVE host → ~3 G slack,
which also serves the virtiofsd page cache for `/mnt/media` streaming and
vzdump reads. Inside ciri, 24 G ≈ 4.3 G current stacks + ~15–16 G resident MoE
model during inference + ~2 G reserved for future apps (Obsidian sync etc.) —
see [proposals/002](proposals/002-local-ai-stack.md) §7. (Before the RAM
upgrade the same arithmetic on 16 G left only ~2 G of true slack, which is what
gated the AI stack's big-model tier.) Unlike LXC caps, VM memory
is reserved while the VM runs. `balloon: 0` disables dynamic reclaim (databases + page cache hate
it; the host isn't overcommitted; VFIO pins memory anyway once a GPU is passed
through) — note it also removes the memory-stats device, so PVE's UI shows
QEMU process size, not guest-actual; true usage comes from the Beszel agent
inside the guest. `qm set 150 --delete balloon` would restore the stats device
while keeping memory fixed.

## Storage layout (two-disk split, implemented 2026-07-11)

| Disk | Size | Holds | Why separate |
|---|---|---|---|
| scsi0 → `/` | 64 G | OS only | a full data disk stops containers but leaves SSH, the OS, and monitoring alive |
| scsi1 → `/data` | 128 G | `/data/docker` (Docker data-root: volumes, container state, logs) + `/data/containerd` (image layers & content) + `/data/stacks` (compose files & bind mounts, owned by `ciri`) | independent online growth; per-disk vzdump policy |
| scsi2 → `/mnt/ai-models` | 64 G | Ollama model weights (2026-07-31) | `backup=0` — re-downloadable, must not inflate the nightly PBS job |
| scsi3 → `/mnt/torrents` | 100 G | in-flight torrent scratch, `incomplete/` (2026-08-23) | `backup=0`, same reason. Keeps random torrent writes off the SMR USB disk; qBittorrent's move-on-completion then writes the finished file to the media share as one **sequential** write ([proposal 005](proposals/005-nfs-media-share.md)) |
| virtiofs0 → `/mnt/photos` | — | geralt's `meteorite/photos` dataset since proposal 019 (`steel/photos` before; Immich originals), dir mapping `photos`, added 2026-07-14 | host dataset stays in the future photos backup path, outside PBS/vzdump; costs the VM live migration + `--vmstate` snapshots (disk-only snapshots and PBS backups verified fine) |
| NFS → `/mnt/media` | — | geralt's `meteorite/media` (drive A since 019; the Seagate USB disk before) over the storage network, `vers=4.2,hard,x-systemd.automount` (2026-08-23, replaced virtiofs1). Since 019 also: `/mnt/media-b` (yennefer, LAN), `/mnt/manga` + `/mnt/books` (geralt `steel`) | an NFS client holds a *network handle*, not a pinned inode — a USB drop heals host-side with **no VM restart**. See below |

Design decisions behind the split (evaluated 2026-07-11):

- **Runaway logs are fixed by caps, not partitions** — a dedicated log
  partition without caps still fills (and breaks logging for every container);
  with caps it's redundant. `daemon.json` caps each container at
  100 MB × 5 files (`local` driver, rotated files compressed). Caveat: that's
  a **size** guarantee, not a **time** one — a crash-looping app can churn
  through its 500 MB in hours. Verify the window empirically once apps run
  (`docker logs --since 336h <ct> | head -1`) and raise a chatty app's
  `logging:` block in its compose file if needed. Hard time-window retention =
  log shipping (Loki), parked per Proposal 001 §5.
- **Two disks, not five partitions.** Fine-grained purpose-sized partitions
  cause the outages they're meant to prevent (premature ENOSPC in one silo,
  unshrinkable free space in another). One coarse OS/data boundary captures
  the blast-radius and backup-granularity value with one moving part.
- **The host was never at risk** — zvols are hard-capped, so a full VM
  filesystem is contained by virtualization anyway. The split protects ciri's
  OS from ciri's apps, nothing more.
- **Root stays 64 G even though the OS needs ~8 G** (evaluated 2026-07-12):
  the zvol is sparse, so the pool is charged for written blocks (~2.6 G), not
  the cap — `discard` + weekly fstrim return deletions, and PBS backs up used
  blocks only. Shrinking would be rescue-media surgery (PVE can't shrink
  disks; ext4 root shrink is offline-only) for a purely cosmetic gain, and a
  reinstall buys the same nothing at higher cost.
- **Sizing**: caps on sparse zvols, not allocations. Growing is online and
  trivial (`qm disk resize` + `resize2fs`); shrinking is effectively
  impossible — grow on evidence. Bulk media never goes here: it lands on an
  external USB HDD on geralt, so replaceable terabytes never touch a VM disk or
  inflate the nightly PBS job protecting the irreplaceable app data on
  scsi0+scsi1 (both backed up by default). (Originally planned as a raw
  `--scsi2` with `backup=0`; virtiofs superseded it once ciri gained virtiofs +
  the GPU — rationale in
  [configs/ciri/jellyfin/README.md](../configs/ciri/jellyfin/README.md).)
- **Media moved from virtiofs to NFS on 2026-08-23** ([proposal 005](proposals/005-nfs-media-share.md)).
  `virtiofsd` resolves `--shared-dir` **once**, at VM start, and pins that inode
  for the life of the process, so every USB drop cost a **cold restart of ciri** —
  all ~20 containers, Immich and Paperless included — to heal a share only the
  media stack uses. That is why 2026-08-10 ran for 12 days. `/mnt/photos` keeps
  virtiofs deliberately: it is an always-present internal SATA disk, so the
  pinning constraint never bites. Verified by fault injection 2026-08-23: heal in
  **13 s**, ciri's uptime unbroken, zero container restarts.

## Runbook (as executed)

### 1. Create the VM (geralt)

```bash
cd /tmp && wget https://cloud-images.ubuntu.com/releases/resolute/release/ubuntu-26.04-server-cloudimg-amd64.img

qm create 150 --name ciri --ostype l26 \
  --machine q35 --bios ovmf --efidisk0 silver-guests:1,efitype=4m,pre-enrolled-keys=0 \
  --cpu host --cores 6 --memory 8192 --balloon 0 \
  --scsihw virtio-scsi-single \
  --net0 virtio,bridge=vmbr0 \
  --serial0 socket --vga serial0 \
  --agent enabled=1,fstrim_cloned_disks=1 \
  --onboot 1

qm importdisk 150 ubuntu-26.04-server-cloudimg-amd64.img silver-guests
qm set 150 --scsi0 silver-guests:vm-150-disk-1,discard=on,iothread=1,ssd=1
qm disk resize 150 scsi0 64G
```

- `--memory 8192` is what was **executed on 2026-07-11**; the VM was raised to
  10240, then to **24576** on 2026-07-31 for the AI stack's MoE tier, and that
  is the current live value. Left as-executed here so the runbook stays a
  faithful record — use 24576 if rebuilding today.
- The EFI vars disk takes `vm-150-disk-0`, so the imported image lands as
  `vm-150-disk-1` — check `qm config 150` before the `--scsi0` attach.
- `--serial0 socket --vga serial0`: cloud images put their console on serial;
  without this the console is a blank VGA screen.
- Resize is absolute (`64G`), not relative; cloud-init's `growpart` expands
  the filesystem into it on boot.

### 2. Cloud-init — complete this BEFORE the first `qm start` (see gotchas)

```bash
qm set 150 --ide2 silver-guests:cloudinit --boot order=scsi0
qm set 150 --ciuser ciri --sshkeys /root/.ssh/authorized_keys \
  --ipconfig0 ip=<LAN_PREFIX>.150/24,gw=<LAN_PREFIX>.1 \
  --nameserver "<LAN_PREFIX>.101 <LAN_PREFIX>.201" \
  --searchdomain kaermorhen.internal
qm start 150
```

First boot runs a cloud-init package upgrade — allow a couple of minutes,
then `ssh ciri@<LAN_PREFIX>.150` (key-only; reusing geralt root's
`authorized_keys` keeps one trust boundary: whatever key reaches geralt
reaches ciri).

### 3. Inside the VM — guest agent + Docker

```bash
sudo apt update && sudo apt install -y qemu-guest-agent
sudo systemctl enable --now qemu-guest-agent
```

Docker from the official repo (per
[docs.docker.com](https://docs.docker.com/engine/install/ubuntu/) — supports
26.04 "resolute"):

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] \
  https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo $VERSION_CODENAME) stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list
sudo apt update && sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker ciri    # re-login to take effect
docker run --rm hello-world
```

### 4. Monitoring wiring

- **Beszel**: hub UI (`http://<LAN_PREFIX>.204:8090`) → Add System `ciri`,
  host `<LAN_PREFIX>.150` → run the generated agent install command in the VM.
  **Decline the script's auto-update prompt** (house policy: the stack updates
  when we choose). Per-container Docker stats appear on the dashboard.
- **Uptime-Kuma** (`http://<LAN_PREFIX>.104:3001`): Ping monitor for `.150` —
  Kuma shares the node, but a VM crash isn't a node crash.

### 5. Data disk + Docker relocation + log caps (2026-07-11)

Done while Docker was still empty (hello-world only) — so a fresh `data-root`,
no migration.

```bash
# geralt — new 32 G sparse zvol, hot-plugged (no VM reboot needed)
qm set 150 --scsi1 silver-guests:32,discard=on,iothread=1,ssd=1
```

```bash
# ciri — verify the new disk is sdb (32G, bare) BEFORE mkfs
lsblk -o NAME,SIZE,TYPE,MOUNTPOINTS,MODEL
sudo mkfs.ext4 -L data /dev/sdb   # deliberately no partition table: future
                                  # grow = qm disk resize + resize2fs, no growpart

sudo mkdir /data
echo 'LABEL=data /data ext4 defaults,noatime,nofail 0 2' | sudo tee -a /etc/fstab
sudo systemctl daemon-reload && sudo mount -a
# LABEL survives device renames; nofail = a dead data disk degrades boot
# instead of dropping to emergency mode and killing SSH

sudo mkdir -p /data/docker /data/stacks
sudo chown ciri: /data/stacks
```

```bash
# ciri — relocate Docker + cap logs (stop BOTH units, see gotchas)
sudo systemctl stop docker.service docker.socket
sudo tee /etc/docker/daemon.json <<'EOF'
{
  "data-root": "/data/docker",
  "log-driver": "local",
  "log-opts": { "max-size": "100m", "max-file": "5" }
}
EOF
sudo systemctl start docker.socket docker.service
docker info --format 'root: {{.DockerRootDir}} | logging: {{.LoggingDriver}}'
docker run --rm hello-world
sudo rm -rf /var/lib/docker      # only after the verify above

# Beszel: agents watch / only — add the new fs, then confirm on the hub
sudo systemctl edit beszel-agent   # [Service] Environment="EXTRA_FILESYSTEMS=/data"
sudo systemctl restart beszel-agent
# (superseded 2026-09-02 — the list now covers all four data disks with
#  readable labels; see step 6)

sudo reboot   # prove fstab + docker come back — never skip this
```

```bash
# ciri — move containerd's root too (2026-07-12): on modern Docker the image
# store is containerd's, so data-root alone leaves image layers on the root disk
sudo systemctl stop docker.service docker.socket containerd
# /etc/containerd/config.toml — add top-level line:
#   root = "/data/containerd"
sudo systemctl start containerd docker.socket docker.service
docker run --rm hello-world      # repulls; layers land in /data/containerd
sudo rm -rf /var/lib/containerd  # abandoned pre-move remnant
```

### 6. Beszel extra filesystems — coverage audit (2026-09-02)

ciri mounts four data disks beyond `/`, but the agent only knew about `/data`,
so `/mnt/ai-models`, `/mnt/torrents` and `/mnt/photos` had no usage panel and
no disk alert. Current drop-in
(`/etc/systemd/system/beszel-agent.service.d/override.conf`):

```ini
[Service]
Environment="EXTRA_FILESYSTEMS=/data__docker-data,/mnt/ai-models__ai-models,/mnt/torrents__torrents,/mnt/photos__photos"
Environment="DISK_USAGE_CACHE=5m"
```

- `path__label` (double underscore) sets the hub's display name — otherwise
  panels read `sdb`, `sdc`, `sdd`. Agent ≥ 0.13.2; ciri runs 0.18.7.
- **`/mnt/media` is deliberately absent.** It is the NFS mount of geralt's
  `/mnt/media` — the same physical disk — so monitoring it here would duplicate
  the panel and double-fire the 80 % alert. Watched at the source on geralt;
  mount liveness is Kuma's and `media-mount-health.sh`'s job.
- `DISK_USAGE_CACHE=5m` keeps a stalled network/virtiofs mount from blocking
  the collector on `statfs`.
- `/mnt/photos` is **virtiofs**, not a block device — it reports fine when
  given by mount point, but it is the one entry worth re-checking on the hub
  after an agent upgrade.

Full cross-host rationale and the naming rules:
[monitoring.md](monitoring.md) step 7 (all three agents, audited together).

## Gotchas hit (and the fixes)

- **VM booted on a DHCP address (`.34`), not `.150`; SSH to `.150` timed out.**
  The first `qm start` happened before the cloud-init settings were complete,
  so the image defaulted to DHCP. Cloud-init config must be finished **before
  first boot**; to recover, finish the config and do a full
  **`qm stop 150 && qm start 150`** — PVE only regenerates the cloud-init ISO
  on a fresh start, so a guest-internal reboot won't pick it up. (The stale
  DHCP lease on the router is harmless and expires on its own.)
- **"What's the password?" — there is none.** Cloud images are SSH-key-only;
  console/password logins fail by design. For emergency console access, set
  one after logging in: `sudo passwd ciri` (sudo is passwordless for the
  cloud-init user).
- **Beszel agent install script enabled daily auto-updates** (answered its
  prompt wrong): it plants `beszel-agent-update.timer`. Fix:
  `sudo systemctl disable --now beszel-agent-update.timer`.
- **`qm terminal 150` needs a real TTY** — from a piped/scripted SSH session
  it dies with `tcgetattr … Inappropriate ioctl`. Peek at the serial console
  non-interactively via the socket instead:
  `printf '\r\n' | timeout 4 socat - UNIX-CONNECT:/var/run/qemu-server/150.serial0`.
- **Finding a guest that isn't where it should be**: ping-sweep the DHCP range
  and match the VM's MAC (`qm config 150 | grep net0`) in `ip neigh` — the
  router's lease table isn't scriptable (Boa/GPON captcha), but ARP is.
- **"Docker is down" after editing `daemon.json`** — stopping
  `docker.service` alone isn't enough (`docker.socket` resurrects it on the
  next API call, possibly mid-edit), so the runbook stops both — but then
  **both must be started again**; an edit session that ends with the daemon
  cleanly stopped looks exactly like a crash later.
- **`EXTRA_FILESYSTEMS` wants a mount path, not a device name** —
  `EXTRA_FILESYSTEMS=sdb` shows nothing on the hub; `EXTRA_FILESYSTEMS=/data`
  works.
- **`data-root` does not govern image storage on modern Docker.** Fresh
  Docker 28+ installs default to the **containerd image store**
  (`docker info` shows driver `overlayfs`; classic is `overlay2`), which
  keeps image layers under containerd's root — `/var/lib/containerd`, on the
  root disk — silently defeating a relocated data-root as images accumulate.
  Fix: `root = "/data/containerd"` in `/etc/containerd/config.toml`, restart
  containerd + docker (the moved store starts empty; repull). Verify with
  `du -sh /data/containerd` after a pull.
- **`local` log driver files are binary + compressed** — read logs with
  `docker logs --since/--until <ct>` (handles rotated files), not by grepping
  `/data/docker`. If raw grep-able files ever matter more than compactness,
  switch to `json-file` with the same `max-size`/`max-file` opts.

### Restarting VM 150: leave a gap between `qm stop` and `qm start`

Never `qm reboot 150` — that hits a virtiofsd socket re-bind race and fails about
half the time (documented in [storage.md](storage.md)). But cold stop + start is
**also** not safe back-to-back on this VM, for a different reason: the **GPU**.

```
kvm: -device vfio-pci,host=0000:01:00.0 …: Could not open '/dev/vfio/2': Device or resource busy
TASK ERROR: start failed: QEMU exited with code 1
```

`/dev/vfio/2` stays busy for a moment after QEMU exits, while the kernel tears
down the IOMMU group for `hostpci0`. `qm stop 150 && qm start 150` fires the start
inside that window. Observed 2026-08-23; every earlier restart avoided it purely by
accident, by having another command in between.

Use a gap:

```bash
qm stop 150
sleep 5
qm start 150
```

or wait on the condition rather than a guess:

```bash
qm stop 150
until ! fuser -s /dev/vfio/2 2>/dev/null; do sleep 1; done
qm start 150
```

The error message names neither the GPU nor waiting as the fix, so it is worth
recognising on sight: **`Device or resource busy` on `/dev/vfio/*` means "too
soon", not "broken".**

## Verification (read-only)

```bash
# geralt
qm status 150
qm agent 150 ping && echo agent-ok
qm config 150

# in the VM (ssh lab-ciri)
hostname; ip -4 -br addr show eth0     # ciri, .150/24
cloud-init status                       # done
docker version --format '{{.Server.Version}}'; docker compose version
docker info --format '{{.Driver}} | {{.DockerRootDir}} | {{.LoggingDriver}}'
                                        # overlayfs | /data/docker | local
grep '^root' /etc/containerd/config.toml   # root = "/data/containerd"
sudo du -sh /data/containerd /data/docker
groups ciri                             # includes docker
systemctl is-active docker docker.socket beszel-agent qemu-guest-agent
systemctl is-enabled beszel-agent-update.timer   # disabled
lsblk; grep data /etc/fstab; df -h / /data
systemctl show beszel-agent -p Environment   # EXTRA_FILESYSTEMS: 4 labelled mounts
free -m
resolvectl status | grep -A3 'DNS Servers'
```

Verified 2026-07-11: VM running with the config above, guest agent answering,
`.150` static with Pi-hole DNS + search domain, cloud-init done, Docker
29.6.1 / Compose v5.3.1 with `ciri` in the docker group, root fs grown to
61 G (2.6 G used), Beszel agent active with update timer disabled. Two-disk
split verified same day **including reboot survival**: `/data` mounted by
label, `data-root` at `/data/docker` with `local` logging (100m×5),
old `/var/lib/docker` removed, hello-world runs, hub showing `/data`.
Containerd root move verified 2026-07-12: config set, services active,
hello-world layers landing in `/data/containerd`.

## Stacks

Convention (also in `CLAUDE.md`): each stack lives at `/data/stacks/<stack>/`
in the VM — `compose.yaml` + git-ignored `.env` — and is mirrored in this
repo at `configs/ciri/<stack>/` (compose scp'd verbatim after every change,
plus `.env.example` + README).

| Stack | Since | Purpose |
|---|---|---|
| nebula-sync | 2026-07-12 | hourly Pi-hole sync 101 → 201 + on-demand `sync-now`; cleared both deferred items in [dns.md](dns.md) ([as-built](../configs/ciri/nebula-sync/README.md)) |
| memos | 2026-07-12 | note-taking, port 5230; restored from old-host backup (SQLite DB + assets), historical data verified ([as-built](../configs/ciri/memos/README.md)) |
| sure | 2026-07-13 | personal finance (we-promise/sure **0.7.3**, pinned), port 3000; fresh install, old-host backup deliberately discarded; daily pg_dump via `backup` profile enabled ([as-built](../configs/ciri/sure/README.md)) |
| paperless | 2026-07-14 | document management (**3.0.5**, major upgrade 2026-08-24 — `PAPERLESS_DBENGINE` now mandatory, Whoosh→Tantivy reindex), port 8000; images/PDF ingestion only — no tika/gotenberg ([as-built](../configs/ciri/paperless/README.md)) |
| immich | 2026-07-14 | photo/video library (**v3.1.0**), port 2283; originals on geralt's `meteorite/photos` (was `steel/photos`) via virtiofs at `/mnt/photos`, thumbs/postgres on `/data` ([as-built](../configs/ciri/immich/README.md)) |
| jellyfin | 2026-07-22 | media server (10.11.11), port 8096; NVENC via GTX 1060, media on an external USB HDD (ext4) on geralt via virtiofs at `/mnt/media`, config/cache on `/data`. Media bind now **read-only** (subtitles delegated to Bazarr) ([as-built](../configs/ciri/jellyfin/README.md)) |
| servarr | 2026-07-25 | TV + Movies download/import stack: gluetun (Proton WireGuard **kill-switch verified**) + qBittorrent, Prowlarr, Sonarr, Radarr, Bazarr, Seerr, FlareSolverr. Writers run as dedicated non-root `jaskier` (13000); imports **hardlink** into `/mnt/media/library`. Ports 8080/9696/8989/7878/6767/5055/8191. Open follow-up: Proton port-forward → qBit. Audiobooks (Readarr) dropped as EOL ([as-built](../configs/ciri/servarr/README.md)) |
| ai | 2026-07-31 | local LLM stack — Ollama (11434, OpenAI-compatible LAN API), Open WebUI (8090, chat + web search + RAG), SearXNG (internal-only). GPU via CDI, **shares the 1060 with Jellyfin**; model weights on the `backup=0` scsi2 disk at `/mnt/ai-models`. Drives Sure's AI chat ([proposal 002](proposals/002-local-ai-stack.md), [as-built](../configs/ciri/ai/README.md)) |
| obsidian-sync | 2026-08-05 | CouchDB 3.5.2.1 (5984) as the replication target for Obsidian Self-hosted LiveSync; Obsidian itself runs on the clients (Mac + iPhone, via `https://obsidian.kaermorhen.fyi` since 2026-09-28), and its AI comes from the `ai` stack over the LAN ([as-built](../configs/ciri/obsidian-sync/README.md)) |
| shrink | 2026-09-02 | document size reduction for upload forms: Stirling-PDF (8081 — 8080 is qBit's) + Mazanoke (3474). Stirling's `/tmp` is a **tmpfs**, so working copies of scans never reach the zvol or the PBS job; Mazanoke compresses in the browser and holds no volumes at all ([proposal 009](proposals/009-document-shrinker.md), [as-built](../configs/ciri/shrink/README.md)) |
| n8n | 2026-09-08 | workflow engine (n8n 2.37.10, 5678); first job is HDFC alert SMS → Sure transactions via a relay Gmail + IMAP, regex parser with a local-Ollama fallback, idempotent writes on Sure's `external_id`. Deployed, published and carrying real transactions; SMS→row measured under 1 min 30 s ([proposal 010](proposals/010-bank-alerts-to-sure.md), [stack dir](../configs/ciri/n8n/README.md)) |
| dozzle | 2026-12-06 | live container logs + basic stats in the browser (Dozzle v11.6.1, 8888, `logs.kaermorhen.fyi`); **read-only**: own GET-only socket proxy, actions and shell off, simple login ([as-built](../configs/ciri/dozzle/README.md)) |

## Docker management tools

Two tools with separate jobs. Neither replaces Beszel, which keeps the
*history* (per-container CPU/mem/net over time).

| Need | Tool |
|---|---|
| Logs from a browser or phone, several containers at once, search | **Dozzle**: `https://logs.kaermorhen.fyi` (stack above, read-only) |
| Quick look over ssh: logs, live stats, `docker system df`-style space view, images, volumes, networks, prune, restart | **lazydocker** on the ciri host |

### lazydocker (host binary, not a container)

A single static binary in `/usr/local/bin`, run as `ciri` (already in the
`docker` group, so no sudo). Nothing runs in the background. Unlike Dozzle it
**can change things** (restart, remove, prune), so it's for interactive use only.

Install or upgrade (the user runs this on ciri; latest stable checked 2026-12-06):

```bash
V=0.25.2
cd "$(mktemp -d)"
curl -fsSLO "https://github.com/jesseduffield/lazydocker/releases/download/v${V}/lazydocker_${V}_Linux_x86_64.tar.gz"
curl -fsSLO "https://github.com/jesseduffield/lazydocker/releases/download/v${V}/checksums.txt"
grep " lazydocker_${V}_Linux_x86_64.tar.gz\$" checksums.txt | sha256sum -c -   # must print OK
tar -xzf "lazydocker_${V}_Linux_x86_64.tar.gz" lazydocker
sudo install -m 755 -o root -g root lazydocker /usr/local/bin/lazydocker
lazydocker --version
```

Run it from the Mac in one go: `ssh -t lab-ciri lazydocker`.

Useful views: **Containers** → `[`/`]` move between the Logs, Stats, Env,
Config and Top tabs. **Images** shows size and unused images. `b` is the bulk
menu (prune). After an upgrade round is signed off, prune unused images there or
with `docker image prune -a`: the stale image set is what fills `/data`
(45 G reclaimable on 2026-12-06), not app data.

## Next steps (not yet built)

- **App stacks**: all deployed. Memos 2026-07-12, sure 2026-07-13 (fresh
  install — old-host backup discarded), paperless 2026-07-14, immich
  2026-07-14, jellyfin 2026-07-22, servarr (TV + Movies) 2026-07-25.
- **Audiobooks — dropped 2026-08-24.** Deferred since 2026-07-25 pending servarr
  stability, then abandoned: Readarr is EOL (can't authenticate to qBittorrent
  5.x) so it needed a maintained grabber *and* an Audiobookshelf server, and the
  half-built state was costing more attention than the feature was worth — a
  routed-but-undeployed `books.kaermorhen.fyi` sat at 502 and was the only
  failure in the first smoke test. Route, DNS record and local scaffolding all
  removed; see [proposal 003](proposals/003-reverse-proxy.md) §3. Revisit from
  scratch if audiobooks come back.
- **Immich follow-ups**: backup job done 2026-07-16 (restic → yennefer,
  [scripts/backup/README.md](../scripts/backup/README.md)) — library
  import now unblocked; B2 offsite later — see
  [configs/ciri/immich/README.md](../configs/ciri/immich/README.md).
- ~~**Memos follow-ups**~~ — **done**: `memos.kaermorhen.fyi` on pihole-1
  (synced to pihole-2) and the Kuma HTTP monitor on `:5230`
  ([uptime-kuma.md](uptime-kuma.md)).
- ~~**Sure follow-ups**~~ — **done**: `sure.kaermorhen.fyi` on pihole-1 and a
  Kuma HTTP monitor — pointed at **`https://sure.kaermorhen.fyi`**, not
  `:3000` as planned here, so it also covers the proxy hop
  ([uptime-kuma.md](uptime-kuma.md)).
- **Jellyfin**: deployed + configured 2026-07-22
  ([as-built](../configs/ciri/jellyfin/README.md)). GPU done 2026-07-16 — GTX
  1060 passed through with NVENC/CUDA ([gpu-passthrough.md](gpu-passthrough.md));
  media on an external USB HDD via virtiofs (not the raw `--scsi2` originally
  planned); transcoding (NVENC + tone mapping, AV1 off), DNS record, Kuma
  monitor, and the `/data` grow to 64 GB all done. Remaining: confirm the Beszel
  GPU panel picks up ciri's agent ([monitoring.md](monitoring.md)).
- **App-level backups**: restic/borgmatic dumps to offsite once apps hold
  real data ([backups.md](backups.md) next phase).
- Optional: `qm set 150 --delete balloon` to restore PVE guest-memory
  reporting (memory stays fixed).
- ~~RAM headroom unlocked 2026-07-31~~ — **executed same day**: ciri raised
  10 G → 24 G for the AI stack's MoE tier
  ([proposals/002](proposals/002-local-ai-stack.md) §5/§7). VFIO pins the whole
  guest allocation (`balloon: 0`), so it was sized against real host headroom
  (~3 G slack remains).
