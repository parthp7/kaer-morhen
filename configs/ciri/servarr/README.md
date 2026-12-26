# servarr — download & import stack

> **Storage since [proposal 019](../../../docs/proposals/019-nas-storage-expansion.md) (2026-12-11):**
> two disks, one hardlink contract per disk. **Movies** — Radarr root
> `/data/library/movies`, qBit category `radarr` → `/data/downloads/complete`, on
> drive A (`/mnt/media`, `meteorite/media`). **TV** — Sonarr root
> `/data-b/library/tv`, category `tv-sonarr` → `/data-b/downloads/complete`, on
> drive B (`/mnt/media-b` from yennefer). qBit's default torrent management mode
> is **Automatic** so category paths apply. qBit/Sonarr/Bazarr bind `/data-b` with
> the `x-media-b-guard`. Hardlinks verified on B 2026-12-11. Seerr's Sonarr
> default root is `/data-b/library/tv`. Sonarr lost its `/data` bind 2026-12-26.

Automated acquisition pipeline on **ciri (VM 150)** that feeds **Jellyfin** (movies, TV).
Torrents only, routed through a **Proton VPN** kill-switch (gluetun). Live path:
`ciri:/data/stacks/servarr/`. (Audiobooks deferred — see note under Services.)

## Status — as-built (2026-07-25)

Deployed and serving TV + Movies. Verified:

- **Kill-switch ✓** — qBittorrent runs in gluetun's netns (`NetworkMode: container:<gluetun>`);
  its observed public IP is the Proton VPN IP (Amsterdam), **not** the home IP; gluetun's
  firewall is default-deny (`-P OUTPUT DROP`) with egress only via `tun0` + the WireGuard
  endpoint, so a tunnel drop can't leak torrent traffic. Full stop-the-tunnel test is a
  write action — see "Verify the kill-switch" in the runbook.
- **Hardlinks ✓** — imports hardlink (verified: a Rick and Morty S09 episode shares one
  inode across `/data/downloads/complete/…` and `/data/library/tv/…`, link count 2, `664`,
  owned by `jaskier`). `/data` is a single NFSv4.2 mount backed by one ext4
  filesystem on geralt (was virtiofs until 2026-08-23).
- **Indexers** (2026-12-25) — Nyaa.si (via the gluetun `vpn` proxy), Knaben, The Pirate Bay,
  EZTV, YTS. 1337x is disabled (see step 7). **Root folders** set:
  Sonarr `/data/library/tv`, Radarr `/data/library/movies`. Prowlarr app-sync live.
- **FlareSolverr ✓** up on `:8191`.
- **Missing-mount guards ✓** (2026-07-29) — qBittorrent and the \*arr now refuse to start
  when the media disk is absent, instead of silently using geralt's boot disk. See
  Missing-mount guards below; this closes the gap that caused the 2026-07-27 incident.

**Proton port forwarding — `qbit-port-sync` sidecar, verified working 2026-07-26** (replaces
the non-durable one-shot up-command). Requires qBittorrent's **"Bypass authentication for
clients on localhost" = ON** (step 6). Sidecar corrected 2026-07-26 for the gluetun-v3.5
endpoint move (`/v1/portforward`) and to never push port `0`; confirmed end-to-end (gluetun
forwarded port == qBit live `listen_port` via API, `connection_status: connected`). Note:
**Proton PF is intermittent server-side** — the forwarded port periodically drops to 0
(NAT-PMP refused) until gluetun reconnects to a working server; the sidecar holds qBit's last
good port meanwhile (see Caveats for the manual reconnect).

## Services

| Service | Image tag | URL (from LAN) | Role |
|---|---|---|---|
| gluetun | `qmcgaw/gluetun:v3.41.3` | — | Proton WireGuard egress + kill-switch + port-forward |
| qbittorrent | `lscr.io/linuxserver/qbittorrent:version-5.3.0_v2.1.2` | `http://<CIRI_IP>:8080` | Torrent client (inside gluetun's netns) |
| qbit-port-sync | `alpine:3.21` | — | Applies gluetun's rotating Proton forwarded port to qBittorrent (in gluetun's netns) |
| prowlarr | `lscr.io/linuxserver/prowlarr:version-2.7.0.5723` | `http://<CIRI_IP>:9696` | Indexer manager (feeds all *arr) |
| sonarr | `lscr.io/linuxserver/sonarr:version-4.0.20.3014` | `http://<CIRI_IP>:8989` | TV |
| radarr | `lscr.io/linuxserver/radarr:version-6.4.4.10685` | `http://<CIRI_IP>:7878` | Movies |
| bazarr | `lscr.io/linuxserver/bazarr:version-v1.6.2` | `http://<CIRI_IP>:6767` | Subtitles for Sonarr/Radarr (see [Bazarr](#bazarr--subtitles-reworked-2026-12-14)) |
| seerr | `ghcr.io/seerr-team/seerr:v3.5.1` | `http://<CIRI_IP>:5055` | Request UI (successor to Jellyseerr — see Migration below) |
| flaresolverr | `ghcr.io/flaresolverr/flaresolverr:v3.5.2` | `http://<CIRI_IP>:8191` | Cloudflare solver for Prowlarr indexers |
| maintainerr | `ghcr.io/maintainerr/maintainerr:3.32.0` | `http://<CIRI_IP>:6246` · `https://maintainerr.kaermorhen.fyi` | Library cleanup over Jellyfin watch data (added 2026-11-18, see [Maintainerr](#maintainerr--library-cleanup-added-2026-11-18-proposal-016)) |
| recyclarr | `ghcr.io/recyclarr/recyclarr:9.0.0` | — (no published port) | Syncs quality profiles, custom formats and size limits into Radarr/Sonarr (added 2026-12-09, see [Quality gates](#quality-gates-added-2026-12-09-proposal-020)) |

**Audiobooks deferred:** Readarr was removed — it is EOL (frozen at 0.4.18) and its old
WebUI login can't authenticate to qBittorrent 5.x. Audiobooks were dropped
outright on 2026-08-24 (see [docker-vm.md](../../../docs/docker-vm.md)) rather than
carried as a deferred plan; this stack is TV + Movies.

`<CIRI_IP>` = `<LAN_PREFIX>.150`. Tags verified current 2026-07-24; bump deliberately.

## The hardlink contract (why it's built this way)

Every *arr **and** qBittorrent bind the same host dir `/mnt/media` at `/data`. Downloads
land in `/data/downloads`, imports go to `/data/library/{movies,tv,audiobooks}`. Both are
on **one ext4 filesystem** (geralt's USB HDD, exported to ciri over **NFSv4.2** since
2026-08-23 — virtiofs before that, see
[proposal 005](../../../docs/proposals/005-nfs-media-share.md)), so `*arr` imports are
instant **hardlinks** — the file exists in both `downloads/` (still seeding) and
`library/` (Jellyfin sees it) sharing one inode, using zero extra bytes. Hardlinking
works because both paths are on the *same* NFS mount; NFSv4 passes `link()` through to
the server, where it resolves on the one underlying ext4. This matters: the disk is slow
and copying every import would double the space for nothing. **Never** split downloads
and library into separate mounts — that silently reverts to copy mode.

**One exception, added by 005:** `downloads/incomplete` is nested over the NFS bind from
a local NVMe scratch disk (`/mnt/torrents/incomplete`), so in-flight random writes stay
off the USB disk. Completed files are moved to `downloads/complete` by qBittorrent
itself, back onto the share — so the import is still a hardlink.

**Scratch sizing, and the limits that protect it (revised 2026-09-02).** The
scratch is `scsi3`, **150 G** (grown from 100 G), `backup=0`. Three settings hold
the line together — all three matter, none is sufficient alone:

| Setting | Value | Why |
|---|---|---|
| `scsi3` size | **150 G** | 4K UHD REMUX runs 60–90 G *per title*; the original 100 G was sized for "two season packs + two movies ≈ 80–120 G" |
| `max_active_downloads` | **5** (3 → 2 on 2026-09-02, 2 → 5 on 2026-12-09) | 2 because three concurrent REMUXes (211 G combined) filled the 100 G disk in 56 minutes. Raised to 5 once the quality gates capped grab sizes: 5 × 1080p ≤ 110 G |
| `preallocate_all` | **on** (was off) | a torrent that does not fit now fails at 0 % within seconds, at add time. Sparse mode let it fill silently for an hour, then error *every* in-flight download at once |

These three were the *entire* guardrail until 2026-12-09, when the user
reversed the earlier "no quality cap" decision. Radarr/Sonarr now refuse
Remux/BR-DISK outright and cap sizes — see
[Quality gates](#quality-gates-added-2026-12-09-proposal-020).

With 5 slots, 1080p grabs are capped at 22 G each, so 5 × 22 = 110 G fits.
2160p is opt-in per request and capped at 42.5 G. The disk only overflows if
two long 4K grabs run at the same time as three long 1080p grabs (151 G). If
that happens, preallocation fails the torrent that doesn't fit at 0 %, and you
resume it by hand once space frees up. Note `preallocate_all`
binds only torrents added *after* the change: libtorrent stores the storage mode
in resume data, so anything already in flight stays sparse. Full incident:
[storage.md](../../../docs/storage.md#incident-2026-09-02--torrent-scratch-exhausted-by-three-4k-remuxes).

```
Prowlarr ─(indexers, via FlareSolverr for CF sites)→ Sonarr / Radarr / Seerr(requests)
                              │ grab → qBittorrent API (http://gluetun:8080)
                              ▼
        qBittorrent ─netns→ gluetun ─WireGuard+PF→ Proton VPN → internet
                              │ completes → /data/downloads/complete/…
                              ▼  *arr hardlink-import → /data/library/{movies,tv}
                    Jellyfin (/media)   Bazarr (subs)
                              │ watch data
                              ▼
        Maintainerr ─rules→ "Leaving Soon" collection ─after grace→ Sonarr/Radarr API delete
```

---

## Quality gates (added 2026-12-09, [proposal 020](../../../docs/proposals/020-quality-gates.md))

Recyclarr syncs [`recyclarr/recyclarr.yml`](recyclarr/recyclarr.yml) into Radarr
and Sonarr daily at 04:30 IST ([`settings.yml`](recyclarr/settings.yml)).

| App | Profile | Allows | Upgrades |
|---|---|---|---|
| Radarr | **Standard 1080p** (Seerr default) | Bluray/WEB 1080p, 720p | off |
| Radarr | **4K opt-in** | Bluray/WEB 2160p encodes, then 1080p | on, until Bluray-2160p |
| Sonarr | **Standard 1080p** (Seerr default) | Bluray/WEB/HDTV 1080p, 720p | off |

- **No profile allows Remux, BR-DISK, HDTV-2160p, SD or CAM.** BR-DISK, LQ,
  LQ (Release Title), 3D (Radarr), Extras and Upscaled score −10000 against a
  minimum of 0. `4K opt-in` also rejects DV (w/o HDR fallback).
- **Size limits, MB per minute of runtime:**
  - Radarr: 720p 100, 1080p 130, 2160p 250. That is ≈ 15.6 / 30 G for a
    2-hour film.
  - Sonarr: 720p 80, 1080p WEB/HDTV 100, Bluray-1080p 130.
  - Minimums are the TRaSH values, which reject fakes. They also reject some
    small x265 encodes.
- **Requesting a movie in 4K:** in Seerr's request dialog, pick `4K opt-in` from
  the profile dropdown. Only users with Manage Requests or Advanced Requests
  (or admin) see the dropdown. If no 2160p encode fits the limit, the movie
  comes in at 1080p and upgrades itself later.
- **Never bulk-assign `4K opt-in` to existing titles.** Its upgrades are on, so
  every title with a file outside the profile would be re-downloaded.
- **Edit the file, not the UI.** Recyclarr owns every profile, format and size
  limit in its config, and a UI change is reverted at the next sync. After an
  edit, scp the file to `recyclarr/` (owned 13000, mode 640) and run:

  ```bash
  docker compose exec recyclarr recyclarr sync radarr --preview   # then without --preview
  docker compose exec recyclarr recyclarr sync sonarr --preview
  ```

  A bad config stops the server at startup, and `restart: unless-stopped` turns
  that into a restart loop. Check `docker compose ps recyclarr` after every edit.
- **Escape hatch:** Radarr → Interactive Search lists rejected releases with
  their reasons, and a manual grab overrides the gates for one title.
- **Gotchas:**
  - With upgrades off, a profile still needs `until_quality`. Otherwise Radarr
    and Sonarr refuse to create it: "Cutoff must be an allowed quality or group".
  - Radarr won't delete a profile that a **Collection** still references.
    Collections are under Movies → Collections.
- **No Recycle Bin** is set on either app. A replaced file is deleted, not kept.
- **Secrets:** `RECYCLARR_API_KEY`, `RADARR_API_KEY` and `SONARR_API_KEY` live in
  `.env`, and the config reads them with `!env_var`.

## Bazarr — subtitles (reworked 2026-12-14)

Bazarr is the lab's **only** subtitle writer (uid 13000, sidecars `<video>.en.srt`
next to the media). It hears about every Sonarr/Radarr import live (SignalR sync is on
by default) and searches straight away — **but only for titles that have a language
profile**. Until 2026-12-14 the default profiles were off, so 10 of 11 series and 25 of
28 movies had no profile and Bazarr never searched them: 14 sidecars across 289
videos. How Jellyfin picks the track is in the
[Jellyfin README](../jellyfin/README.md#subtitles--bazarr-fetches-jellyfin-auto-selects-reworked-2026-12-14).

All of this is Bazarr UI state (`./bazarr/config/config.yaml` + its DB), not compose.
**Every Settings page needs *Save* at the top** — leaving the page discards edits (the
default profiles were "set" once and silently not saved).

- **Languages**: one profile, `English-profile` (en, HI not required). *Default
  Settings* → **Series and Movies on, both `English-profile`** — this is what makes new
  downloads automatic. Existing titles were given the profile via *Mass Edit*.
- **Providers** (*Settings → Providers*):

  | Provider | Account | Notes |
  |---|---|---|
  | OpenSubtitles.com | free account | 20 downloads/day; pauses itself at the cap ("DownloadLimitExceeded") and resumes |
  | Embedded Subtitles | — | extracts text tracks already inside the file; no quota; not PGS |
  | Gestdown | — | TV (Addic7ed proxy) |
  | SubDL | free API key | movies + TV; carried most of the 2026-12-14 backlog |
  | YIFY Subtitles | — | movies |
  | AnimeTosho — the newer `animetosho_xyz` entry | AniDB client (below) | anime; looks up by AniDB episode id |

  **AnimeTosho: use the newer entry, not the legacy one.** The legacy `animetosho`
  provider calls `feed.animetosho.org`, which no longer resolves anywhere (NXDOMAIN on
  public resolvers too, checked 2026-12-15) — it fails and is throttled every 10
  minutes. The newer entry calls `feed.animetosho.xyz`, which redirects (308) to
  `feed.animetosho.net`.
- **AniDB** (needed by AnimeTosho): register an **HTTP API** client on anidb.net and put
  its **client name** (lowercase; not a URL, not the project name) and **integer
  version** into Bazarr's AniDB settings. No AniDB login goes into Bazarr. AniDB bans
  clients above ~1 request / 2 s — don't hammer manual searches.
- **Jellyfin** (*Settings → Jellyfin*, new in 1.6): server URL + API key, both
  libraries ticked, update after download, refresh *immediate*.
- **Upgrades**: *upgrade subs* on (7 days), so a hearing-impaired `.en.hi.srt` may later
  be replaced by a plain one.

Backlog result (2026-12-14/15): 248 wanted episodes + 19 movies → everything except the
anime *Overflow*, which needed AnimeTosho; its first episodes then fetched at ~94 %
score.

**Still to verify:** one real new download going import → Bazarr → sidecar → Jellyfin
with no manual step.

## Seeding policy (added 2026-11-18, [proposal 016](../../../docs/proposals/016-maintainerr.md))

**Why it exists:** under the hardlink contract, deleting a library file removes
only one of its two links. Until 2026-11-18 qBittorrent seeded forever, so
`downloads/complete` (822 G) held nearly every library file a second time, and
**no deletion from the library could free a single byte**. The torrent copy
has to go too. Without this policy, Maintainerr reclaims nothing.

| Where | Setting | Value |
|---|---|---|
| qBittorrent → BitTorrent → Seeding Limits | ratio | **2.0** |
| | total seeding time | **20160 min (14 days)** |
| | inactive seeding time | off |
| | then | **Stop torrent**. *Not* "Remove": the *arr must remove it so their history stays consistent |
| qBittorrent → BitTorrent → Torrent Queueing | max active uploads / torrents | **-1** (unlimited) |
| | max active downloads | **2**, unchanged; it guards the scratch disk (above) |
| | don't count slow torrents | **off**, because it would also exempt stalled downloads from the cap of 2 |
| qBittorrent → Speed | global upload limit | 2000 KiB/s (≈ 16 Mbit/s; qBit's unit is KiB/s, 1 Mbit/s ≈ 122 KiB/s) |
| Sonarr / Radarr → Download Clients → qBittorrent | Remove Completed | **on** |

With this, qBit stops a torrent at whichever limit comes first. Sonarr or Radarr
then removes the torrent and its `downloads/complete` copy, and the library
link stays. Public indexers only, so there are no tracker ratio obligations.

**Three traps, all hit on day one:**
- **Force-started torrents ignore share limits.** qBit skips them when it
  enforces limits. Six had seeded to ratios of 84–188 over 86 days. Never leave
  a torrent on Force Start.
- **Seeding time counts only while a torrent is active.** With queueing at 3
  uploads / 5 torrents, 65 torrents (445 GiB) sat `queuedUP` with at most 1.7
  days of seeding time since July and would never reach 14 days. Hence the
  unlimited active uploads/torrents above.
- **The *arr only remove torrents they imported and that qBit stopped at a
  limit.** Manual adds, and torrents stopped by hand below a limit, stay until
  someone removes them. Check `find downloads/complete -type f -links 1`
  occasionally: a file with link count 1 has no library twin.

---

## Maintainerr — library cleanup (added 2026-11-18, [proposal 016](../../../docs/proposals/016-maintainerr.md))

`http://<CIRI_IP>:6246` or `https://maintainerr.kaermorhen.fyi`. Maintainerr
evaluates rules against Jellyfin watch data (all users) and Seerr requests,
puts the matches in a "Leaving Soon" collection on Jellyfin's home screen, and
after the grace period acts **through the Sonarr/Radarr API**.

- **No media mount, by design.** It never touches files itself, so it has no
  `/data` bind and needs no media guard. The hardlink contract is out of its
  reach.
- **Runs as `jaskier` (13000)** via `user:`. `./maintainerr` (SQLite DB, logs,
  overlays) is chown'd 13000:13000.
- **Connections:** Jellyfin at `http://<CIRI_IP>:8096`, because Jellyfin is in
  its own stack and network, the same way Seerr reaches it. Sonarr, Radarr and
  Seerr by container name on `servarr_net`. A shared Docker network with
  Jellyfin was considered and dropped (proposal 016 §3).
- **No login of its own.** That is acceptable only because `*.kaermorhen.fyi`
  is LAN + tailnet only.
- **Exclusion tag** `maintainerr-keep` is on for Sonarr and Radarr, with
  removal on un-exclude. It is a one-way label (Maintainerr → *arr). Never
  reuse an existing *arr tag name for it: *arr tags bind indexers, clients and
  profiles.
- **Schedule:** rules every 8 h (`0 0-23/8 * * *`), collection actions every
  12 h (`0 0-23/12 * * *`).
- **Health:** `/api/health/ready` → `{"status":"ok",…,"database":"ok"}`. This is
  both the image's Docker healthcheck and the Kuma monitor.

**Rule groups** (full tables in proposal 016 §4 phase 3):

| Group | Matches | Action |
|---|---|---|
| Movies — watched and stale | viewed ≥ 1×, last view > 60 days ago, not a Jellyfin favourite | **Do nothing** (review), 30-day grace |
| Seasons — finished, gone stale | someone watched every episode, newest view > 30 days ago, not the latest/airing season, show/season not favourited | **Do nothing** (review), 30-day grace |

Planned final actions: "Unmonitor and delete files" for movies, and "Unmonitor
and delete season" for seasons, **not** "+ delete show if empty", which would
drop a continuing show from Sonarr. Both with *Force delete Seerr request*.

> **UI gotcha (v3.32.0): picking or changing the Radarr/Sonarr server resets
> the action to Delete.** The default on save is Delete too. Set the server
> first and the action **last**, then confirm with
> `curl -s http://<CIRI_IP>:6246/api/collections`. `arrAction` must be `4`
> (DO_NOTHING); `0` is DELETE. Both groups were first saved as Delete this way
> and were caught before the rules ever ran.

---

## Missing-mount guards (added 2026-07-29 — do not remove)

The hardlink contract above assumes `/data` really is the USB media disk. On
**2026-07-27 it wasn't**, and this stack ran for 16 hours against an empty
directory on geralt's boot disk: virtiofsd had pinned the placeholder that
existed 2 seconds before the disk mounted. Docker's default
`create_host_path: true` then *created* `downloads/` there, qBittorrent attached
to it, and all 20 torrents went `missingFiles`/`error` while every dashboard
stayed green. Full write-up in
[storage.md](../../../docs/storage.md#incident-2026-07-27--28--virtiofs-served-the-wrong-filesystem).

Jellyfin survived that day only because it already had a guard. These are its
equivalents:

| Service | Guard | Why this shape |
|---|---|---|
| qbittorrent | `create_host_path: false` on the `/mnt/media/downloads` bind | it binds a **subpath**, so the guard works directly |
| radarr / bazarr (sonarr: `/mnt/media-b/library` → `/media-b-guard`) | read-only `/mnt/media/library` → **`/media-guard`**, `create_host_path: false` (the `x-media-guard` anchor) | they bind the **parent** `/mnt/media`, which exists in the VM even with no disk (ciri's own fstab uses `nofail`), so a guard on `/data` would never fire |

`/media-guard` is deliberately mounted **outside `/data`** and read-only. It is a
start-time assertion and nothing reads it — putting a second mount inside the
`/data` tree would perturb the one contract this stack depends on. If
`/mnt/media/library` is absent, the container refuses to start rather than
writing to the wrong filesystem.

These guards are **load-bearing by design, and more so since 2026-08-23**: with
proposal 005, `/mnt/media` left the VM 150 hookscript's share list *entirely* —
it is NFS now, not virtiofs, so there is no start-time inode for the hypervisor
to pin or check. The hookscript no longer looks at the media path at all, and
ciri boots without it by design so Immich/Paperless/memos/sure keep running.
These container-level guards are now the **only** thing holding the media stack
back off the wrong filesystem. See
[`scripts/proxmox/vm150-require-virtiofs.sh`](../../../scripts/proxmox/vm150-require-virtiofs.sh)
(name kept for history; it guards the remaining virtiofs shares, not media).

They prove the path **exists**; proving it's the *right* filesystem is the
`ciri media mount` Push monitor ([uptime-kuma.md](../../../docs/uptime-kuma.md)).

### Acceptance test — executed 2026-07-29 ✓

The whole chain was exercised for real, not just reasoned about: `/mnt/media`
was unmounted on geralt and VM 150 started without it. Observed exactly as
designed —

- **ciri booted normally.** The hookscript's *advisory* tier warned and let the
  VM start, so Immich, Paperless, memos and sure stayed up and green in Kuma.
- **jellyfin, qbittorrent, sonarr, radarr, bazarr refused to start.** The bind
  guards held the media stack back rather than letting it attach to the boot
  disk — the 2026-07-27 failure mode, now impossible to reach silently.
- **Restoring the mount brought everything back** with no manual repair.

That asymmetry — VM up, media stack down — is the entire point of the advisory
tier, and it is now verified behaviour rather than a design intention.

## Permissions model (least privilege)

No app has root write access to the media location. Writers run as one dedicated
non-root service account; readers are read-only.

| App | Runs as | `/mnt/media` access | Scope |
|---|---|---|---|
| qBittorrent | `jaskier` (13000) | **rw** | `downloads/` **only** (no library) |
| Sonarr / Radarr | `jaskier` (13000) | **rw** | full tree (import: read `downloads/`, hardlink into `library/`) |
| Bazarr | `jaskier` (13000) | **rw** | writes subtitle sidecars into `library/` |
| Prowlarr / FlareSolverr / qbit-port-sync | n/a | **none** | never touch media (indexers / CF-solver / port-sync only) |
| Seerr | `node` (**1000**) | **none** | never touches media — config-only, so it sits outside the `jaskier` model deliberately (uid is baked into the image) |
| Maintainerr | `jaskier` (13000) | **none** | never touches media directly. It deletes only by asking Sonarr/Radarr over their API, so every deletion still goes through the *arr's own `jaskier` write |
| Audiobookshelf | root process | **ro** | `library/audiobooks` read-only — cannot modify media |
| Jellyfin | root process | **ro** (recommended, step 1a) / rw (current) | `library` — read-only removes its only root-write on media |

- **`jaskier` (uid/gid 13000) is a dedicated account** (system, no login, no home),
  separate from the human `ciri` user (1000) and from root — a compromised download client
  can only reach what `jaskier` owns (the media tree), nothing of yours.
- **qBittorrent can't see the library at all** — even fully compromised it can only write
  under `downloads/`.
- **Readers are read-only** — Jellyfin/Audiobookshelf physically cannot delete or alter
  library files even though their process is root.
- Files land `664`, dirs `2775` (setgid) via `UMASK=002` + the setgid bit, so every writer
  in group `jaskier` (13000) can manage each other's imports and root readers can still read.

---

## First-time deploy runbook

> Convention: **you run all write/`docker` commands** (on ciri via `ssh lab-ciri`);
> Claude only runs read-only checks. `qm` commands run on **geralt** (`ssh lab-geralt`).
> Steps marked ⚙️ change system state — run them yourself.

### 0. ~~(Recommended first) Give ciri more RAM — 8 GB → 10 GB~~ — DONE, SUPERSEDED

> ⚠️ **Do not run the command in this step.** It is kept as a record of what was
> executed on 2026-07-25, when geralt had 16 GB and ciri 8 GB. geralt now has
> **32 GB** and ciri is at **24576 MB** ([docker-vm.md](../../../docs/docker-vm.md),
> [proposal 002](../../../docs/proposals/002-local-ai-stack.md)) — re-running
> `--memory 10240` today would *shrink* ciri by 14 GB and break the AI stack.

Original rationale: ciri at 8 GB had only ~4 GB free and this stack adds
~1.7–2 GB active (Immich ML can also spike 1–2 GB). geralt (16 GB then) had
room: ~2 GB free + 8 GB swap, ARC pinned at 2 GB. Bumping ciri to 10 GB left
geralt ~2 GB host headroom (the safe floor at the time; 11 GB was the hard
ceiling). Memory hot-plug isn't enabled, so it needed a reboot of ciri:

```bash
# ⚙️ HISTORICAL — superseded, see the warning above.
ssh lab-geralt 'qm shutdown 150 && sleep 20 && qm set 150 --memory 10240 && qm start 150'
```

If deploying this stack fresh on a smaller ciri, the fallback still applies:
deploy **core-first** (gluetun, qbittorrent, prowlarr, sonarr, radarr) and add
bazarr/seerr/flaresolverr later.

### 1. ⚙️ Create the `jaskier` service account, subdirectories, and ownership (on ciri)
The writers run as a **dedicated non-root, non-login account `jaskier` (uid/gid 13000)** —
the bard of the lab, fitting for a media/entertainment stack; not root, not your `ciri`
user. `/mnt/media/*` is currently `root:root`, so create the account and hand it the tree:
```bash
# dedicated service account: no home, no login shell (uid 13000 is above the
# system range, so no -r — that flag only warns and changes nothing here)
ssh lab-ciri 'sudo groupadd -g 13000 jaskier 2>/dev/null; sudo useradd -u 13000 -g 13000 -M -s /usr/sbin/nologin jaskier 2>/dev/null; id jaskier'
# directories
ssh lab-ciri 'sudo mkdir -p /mnt/media/downloads/{incomplete,complete} /mnt/media/library/audiobooks'
# own the tree to the service account
ssh lab-ciri 'sudo chown -R 13000:13000 /mnt/media/downloads /mnt/media/library'
# dirs: rwx owner+group, r-x others (so a root-run reader like Jellyfin can read);
# setgid so imports keep gid 13000. Files become 664 via the containers' UMASK=002.
ssh lab-ciri 'sudo find /mnt/media/downloads /mnt/media/library -type d -exec chmod 2775 {} +'
```
Now the writers (uid 13000) own downloads + library and can create/hardlink/delete;
readers get through as follows: **Audiobookshelf** mounts read-only; **Jellyfin** either
mounts read-only (recommended — see step 1a) or, if left as-is, reads fine as root over the
`o+rx` dirs. No app needs root *write* on the media location.

### 1a. ⚙️ (Recommended) Make Jellyfin read-only on the media location
Jellyfin currently binds `/mnt/media/library` **read-write** and runs as **root** — the one
app with root write access to media, added 2026-07-23 so its OpenSubtitles plugin could
save `.srt` sidecars. **Bazarr (uid 13000) now owns subtitles**, so Jellyfin no longer needs
to write. To close it: in `configs/ciri/jellyfin/compose.yaml` re-add `read_only: true` to
the `/media` bind, redeploy Jellyfin, and in the Jellyfin UI turn OFF the OpenSubtitles
plugin's "save alongside media" (or disable the plugin) so Bazarr is the single subtitle
writer. See the Jellyfin README's "Why the media bind is read-write" section for the
original trade-off. *(Confirm before doing this — it changes that documented decision.)*

### 2. ⚙️ Stage the stack files (on ciri)
```bash
# copy compose.yaml + .env.example from this repo into the live stack dir
ssh lab-ciri 'mkdir -p /data/stacks/servarr'
scp configs/ciri/servarr/compose.yaml     lab-ciri:/data/stacks/servarr/
scp configs/ciri/servarr/.env.example     lab-ciri:/data/stacks/servarr/
ssh lab-ciri 'cd /data/stacks/servarr && cp -n .env.example .env && chmod 600 .env'
```

### 3. ⚙️ Fill in `.env` (on ciri) — Proton WireGuard key
In the **Proton VPN portal → Downloads → WireGuard**: create a NEW config with
**NAT-PMP (Port Forwarding) ON** and a **P2P** server, then put its `PrivateKey` into
`PROTON_WG_PRIVATE_KEY` and its `Address` into `WIREGUARD_ADDRESSES` (Proton standard is
`10.2.0.2/32`). Edit with `ssh lab-ciri` + your editor, or edit locally and re-scp.

### 4. ⚙️ Bring it up (on ciri)
```bash
ssh lab-ciri 'cd /data/stacks/servarr && docker compose config >/dev/null && docker compose up -d'
ssh lab-ciri 'cd /data/stacks/servarr && docker compose logs -f gluetun'   # watch tunnel + "port forwarded"
```

### 5. Validate the kill-switch (mandatory before adding any torrent)
Read-only checks (qBittorrent is alpine → use `wget`, not `curl`; qBit shares gluetun's
netns so its public IP == the VPN's):
```bash
# home/host public IP (baseline, NOT via VPN):
ssh lab-ciri 'curl -s http://checkip.amazonaws.com'
# VPN public IP + forwarded port (gluetun control server):
ssh lab-ciri 'docker exec gluetun wget -qO- http://127.0.0.1:8000/v1/publicip/ip; echo; docker exec gluetun wget -qO- http://127.0.0.1:8000/v1/openvpn/portforwarded; echo'
# qBittorrent's OWN observed public IP — MUST equal the VPN IP, never the home IP:
ssh lab-ciri 'docker exec qbittorrent wget -qO- http://checkip.amazonaws.com; echo'
# gluetun firewall — expect default DROP + egress only via tun0/WG endpoint (the kill-switch):
ssh lab-ciri 'docker exec gluetun iptables -S'
```
Full leak test (⚙️ write action — stops a container): with the tunnel down, qBittorrent
must lose all connectivity, proving no fall-back to the home line:
```bash
⚙️ ssh lab-ciri 'docker stop gluetun'
   ssh lab-ciri 'docker exec qbittorrent wget -qO- --timeout=8 http://checkip.amazonaws.com; echo "exit=$?"'   # must TIME OUT / fail
⚙️ ssh lab-ciri 'docker start gluetun'   # then: docker restart qbittorrent (re-attaches to the netns)
```

### 6. qBittorrent first-run
- Get the temporary admin password: `ssh lab-ciri 'docker logs qbittorrent | grep -i password'`.
- Open `http://<CIRI_IP>:8080`, log in, **set a real password**.
- Tools → Options → **Web UI → tick "Bypass authentication for clients on localhost"**
  (**required** — lets the `qbit-port-sync` sidecar set the forwarded listen port without creds).
- Tools → Options → **Web UI → "Trust the following reverse proxies list"** = `<LAN_PREFIX>.102`
  (the Caddy LXC; `.202` until the 2026-11-17 move to geralt). This is what makes logins log the **real client IP** instead of attributing
  every request arriving by name to the proxy — where five bad passwords ban the proxy and lock all
  users out over the domain while the bare IP keeps working.
  It also, independently, satisfies qBit's CSRF check when a proxy rewrites the `Host` header:
  that is how the WebUI was unblocked at `qbit.kaermorhen.fyi` on 2026-08-25, before the
  offending rewrite was removed from the Caddy side. Both halves are in place now; see
  proposal 003 §7 for the full story.
- Downloads: default save path `/data/downloads/complete`, incomplete `/data/downloads/incomplete`,
  keep incomplete in that separate folder.
- Downloads → **"Pre-allocate disk space for all files" = ON** (set 2026-09-02). This is what
  makes an oversized grab fail loudly at 0 % instead of filling the scratch disk silently over
  an hour and then erroring every in-flight torrent at once.
- Tools → Options → BitTorrent → **Maximum active downloads = 2** (was 3). See the scratch
  sizing table above — with 4K REMUX in the mix this is a capacity limit, not a bandwidth one.

### 7. Prowlarr → *arr wiring (TV + Movies)
- **Apps**: Prowlarr (`:9696`) → Settings → Apps → add **Sonarr** (`http://sonarr:8989`) and
  **Radarr** (`http://radarr:7878`), pasting each app's API key (its Settings → General →
  Security). Prowlarr then pushes indexers to both.
- **FlareSolverr proxy** (for Cloudflare-protected indexers): Prowlarr → Settings → Indexers
  → **Proxies** → `+` → **FlareSolverr**, Host `http://flaresolverr:8191`, Tags e.g.
  `flaresolverr`. Then on each indexer that needs it (e.g. EZTV), add the same tag so
  Prowlarr routes it through the solver. Cloudflare-free indexers (TPB, YTS) need no tag.
- **VPN proxy** (for indexers the ISP blocks): Prowlarr → Settings → Indexers → **Proxies**
  → `+` → **Http**, Host `gluetun`, Port `8888`, no username/password, Tag `vpn`. Then add
  the `vpn` tag to **Nyaa.si** only. Never leave the proxy itself untagged, and leave
  Settings → General → Proxy off, so other indexers and the *arr links stay direct.
  - *Why:* on 2026-12-24, 9 of 11 requests to `nyaa.si` over the home line were reset during
    the TLS handshake, while 5 of 5 through gluetun worked, and the same server IP answered
    under another hostname. That points to an ISP block by hostname. Prowlarr reports it as
    "Unable to connect to indexer" and disables the indexer, so Sonarr finds nothing.
  - *Trade-off:* if gluetun is down, Nyaa searches fail; other indexers keep working.
  - *Verified 2026-12-25:* 5 of 5 requests through the proxy returned 200, and a Prowlarr
    search on Nyaa returned 75 results.
  - **1337x cannot be fixed this way** (tested 2026-12-25, failing since 2026-12-04). All five
    official mirrors fail on both routes, with FlareSolverr too. Home line: connection resets
    or `error code: 1006` (Cloudflare: this IP is banned). VPN: `.st`, `x1337x.cc` and
    `x1337x.eu` return 1006; `.to` and `x1337x.ws` give a challenge FlareSolverr can't solve.
    Disabled, and replaced by **Knaben** (an aggregator that also covers Nyaa and The Pirate Bay;
    direct, no tag).
- **Indexers**: Prowlarr → Indexers → Add Indexer → pick sites (start with public torrent
  ones: The Pirate Bay, Knaben, YTS for movies, EZTV for TV, Nyaa.si for anime). Test → Save.
- **Download client**: in Sonarr/Radarr → Settings → Download Clients → add **qBittorrent**,
  host `gluetun`, port `8080` (qBit lives in gluetun's netns — address it by the gluetun
  container name), your qBit login. Test → Save.
- **Root folders**: Sonarr `/data/library/tv`, Radarr `/data/library/movies`
  (Settings → Media Management → Root Folders). Confirm the app reports hardlinking is possible.

### 8. Seerr (`:5055`) & Bazarr (`:6767`)
- Seerr: sign in with Jellyfin — point it at Jellyfin `http://<CIRI_IP>:8096` (cross-network,
  use the IP not the container name), then connect Radarr `http://radarr:7878` and
  Sonarr `http://sonarr:8989`.
- Bazarr: Settings → connect Sonarr `http://sonarr:8989` and Radarr `http://radarr:7878`;
  then languages, default profiles and providers as in
  [Bazarr — subtitles](#bazarr--subtitles-reworked-2026-12-14). Bazarr is the only
  subtitle writer; Jellyfin runs no subtitle plugin.

### 9. Verify a real hardlink import
Grab one small item in Sonarr/Radarr. After it imports:
```bash
ssh lab-ciri 'docker exec sonarr sh -c "find /data-b/downloads/complete -type f | head -1 | xargs ls -li; echo ---; find /data-b/library/tv -type f | head -1 | xargs ls -li"'
```
The download and the library copy should show the **same inode** and **link count ≥ 2** →
hardlink confirmed (not a copy). Then Jellyfin → the library → **Scan Library Files**.

---

## Integrate with the rest of the lab
- **DNS** (edit **pihole-1 / LXC 101 only**; nebula-sync mirrors to pihole-2 hourly): add
  A-records → `<LAN_PREFIX>.150` for the UIs you want named, e.g.
  `prowlarr / sonarr / radarr / qbittorrent / seerr.kaermorhen.internal`.
- **Uptime-Kuma** (LXC 104): 7 monitors added 2026-07-26 (full table in
  [uptime-kuma.md](../../../docs/uptime-kuma.md)) — HTTP-Keyword on the `/ping` endpoints for
  prowlarr/sonarr/radarr, keyword checks for bazarr/seerr/flaresolverr, and a plain HTTP
  check on qbittorrent `:8080` that **doubles as gluetun liveness**. `gluetun` and
  `qbit-port-sync` have no LAN HTTP endpoint — covered by Beszel. These 7 are **liveness only**:
  they cannot see a VPN leak or port-forwarding stuck at 0.
- **`servarr vpn health` Push monitor** (added 2026-07-29) closes exactly that gap, fed by
  [`servarr-vpn-health.sh`](../../../scripts/monitoring/servarr-vpn-health.sh) on a 180 s
  timer. It makes a real outbound request **from inside gluetun's netns** and compares the
  answer to ciri's own public IP — a leak or a dead tunnel is a hard alert; a forwarded port
  of 0 is soft and only escalates after ~30 min, matching the transient-PF caveat above.
  Details in [uptime-kuma.md](../../../docs/uptime-kuma.md#the-servarr-vpn-push-monitor-added-2026-07-29--and-what-it-actually-proves).
  It is an assurance check sampling every 3 minutes, **not** a replacement for the
  kill-switch — the `network_mode: "service:gluetun"` binding is still the actual protection.
  Since 2026-10-20 it also **auto-fixes** a stranded qBittorrent, an orphaned one (since
  10-21), a stuck port-sync and an
  exited PF service with an ordered restart ladder
  ([`servarr-vpn-remediate.sh`](../../../scripts/monitoring/servarr-vpn-remediate.sh)),
  and sends an ntfy each time it does.
- **Maintainerr** (added 2026-11-18): Kuma HTTP-Keyword monitor `maintainerr` on
  `/api/health/ready` (keyword `"database":"ok"`) in `media-stack`;
  `maintainerr.kaermorhen.fyi` A record → proxy on pihole-1, plus a Caddy host block on
  LXC 102; Homepage tile with the `maintainerr` widget (no API key, reads
  `/api/storage-metrics`).
- **Beszel**: agents inside ciri, so all 11 servarr containers appear automatically with
  per-container CPU/mem/net.
- **Backups:** these `./config` dirs, `./maintainerr` (rules, exclusions,
  collection history) and `./recyclarr` (config + sync state) live on ciri's `/data` disk → already covered by the
  nightly PBS `--all` job. The media on `/mnt/media` stays unbacked/disposable by design.

## Migration: Jellyseerr → Seerr (2026-08-24)

The Jellyseerr and Overseerr projects **merged into a single successor, Seerr**
(`ghcr.io/seerr-team/seerr`). Both predecessors are deprecated and get no further
releases, so this stack moved `fallenbagel/jellyseerr:2.7.3` → `ghcr.io/seerr-team/seerr:v3.4.1`.
The container, the compose service key and the on-disk config dir were all renamed
`jellyseerr` → `seerr` at the same time.

**Three things differ from Jellyseerr, all load-bearing:**

- **It runs as the non-root `node` user (uid 1000)**, where Jellyseerr ran as root. The
  config dir must be `chown -R 1000:1000` or Seerr cannot write its own DB. Do **not** add
  a `user:` directive — upstream forbids overriding it, and `PUID`/`PGID` do nothing here
  (the uid is baked into the image). Note this is uid 1000 = the human `ciri` user, *not*
  `jaskier` (13000) like the writers. That is a deliberate, safe deviation from the
  ownership model: Seerr holds only its own config on NVMe and has **no media mount at
  all**, so it is outside the `jaskier` contract entirely.
- **`init: true` is required** — the image ships no init process, so without it PID 1
  reaps nothing and zombies accumulate.
- **The DB migration is automatic and ONE-WAY.** Seerr rewrites the Jellyseerr database in
  place on first start. Re-pinning the old tag is therefore *not* a rollback; the only way
  back is the pre-migration tarball taken while the container was stopped:
  `/data/backups/jellyseerr-pre-seerr-<date>.tar.gz`.

**The `./seerr` bind has no missing-mount guard, and cannot have one.** Every
media-adjacent bind in this stack uses `create_host_path: false` to fail loud, but this
path is stack-local, so it uses short syntax where `create_host_path` defaults to **true**.
If the directory rename ever fails or is misspelled, Docker silently creates an empty
`seerr/` and Seerr comes up as a *pristine install that looks perfectly healthy* — no
users, no request history, no Jellyfin link — and reports a successful migration. Always
`ls -la /data/stacks/servarr/seerr` and confirm `settings.json` and `db/` are present
**before** `docker compose up -d seerr`.

**Three settings must be set in the UI after migrating** (they are not in compose,
and the first was wrong under Jellyseerr too):

| Setting | Where | Value |
|---|---|---|
| Enable Proxy Support (`network.trustProxy`) | Settings → Network | **on** |
| Application URL (`main.applicationUrl`) | Settings → General | `https://requests.kaermorhen.fyi` |
| Application Title (`main.applicationTitle`) | Settings → General | `Seerr` |

`trustProxy` was `false` in the pre-migration Jellyseerr config as well — this is a
long-standing misconfiguration that Seerr merely started reporting. Left off, Express
rejects Caddy's `X-Forwarded-For` and throws `ERR_ERL_UNEXPECTED_X_FORWARDED_FOR` on
**every request**: client IPs are logged as the Caddy LXC rather than the real client,
and rate limiting keys on the proxy, so one noisy client can rate-limit everyone. Fixed
2026-08-24; the error stopped immediately on restart. Do not hand-edit `settings.json`
for these — Seerr owns that file and rewrites it, the same trap as Jellyfin's
`system.xml`.

**Nothing outside the stack needed changing.** The Caddy route matches on
`Host: requests.kaermorhen.fyi` and proxies to a literal `<CIRI_IP>:5055` — and Caddy runs
in LXC 202 on *yennefer*, a different host, with no access to `servarr_net`, so it could
not resolve the container name even if it wanted to. Internal DNS records are per-guest,
not per-service. The Uptime Kuma monitor keeps the same URL
(`http://<CIRI_IP>:5055/api/v1/status`) and keyword (`version`); only its label was
renamed, which is cosmetic.

## Caveats
- **Seerr's update check logs a warning every ~30 s, and it is not Seerr's fault.**
  `[GitHub API]: Failed to retrieve GitHub releases … Client network socket
  disconnected before secure TLS connection was established`. Diagnosed 2026-08-24 and
  **deliberately left unfixed** — it costs only the "is a newer version available"
  banner. Requests, Jellyfin sync and the Sonarr/Radarr hand-off are all unaffected.
  What it is: **certain destination IPs are unreachable for TLS from this line**, not a
  DNS or SNI problem. TCP connects and the ClientHello goes out, then no ServerHello ever
  comes back. Within one `/24`, `github.com` (`20.207.73.82`) works while
  `api.github.com` (`.85`) and `codeload.github.com` (`.88`) time out; the
  `githubusercontent.com` hosts (`185.199.x`) are fine. Swapping SNI proves it follows
  the **IP**, not the hostname — `api.github.com` presented to `.82` succeeds, and
  `github.com` presented to `.85` fails. DNS is identical from pihole, `1.1.1.1` and
  `8.8.8.8`, so nothing is being hijacked. It affects untouched containers too
  (`prowlarr` fails the same fetch), so it long predates the Seerr migration.
  Incidental finding while probing: the WAN path MTU is **below 1500** — a 1500-byte
  packet to `1.1.1.1` is dropped while 1400 passes, though every ciri interface is
  MTU 1500. That is unrelated to this symptom but worth its own look someday.
- **When the scratch disk fills, the pipeline stops — it does not degrade.** Three
  behaviours compound, and none of them self-heals (learned 2026-09-02):
  1. **qBittorrent never retries an errored torrent.** It stays errored after space is
     freed and needs a **manual resume**. Restarting the container or the VM does *not*
     help — it rechecks, resumes, and re-errors in seconds if space is still short.
  2. **Errored torrents still hold download-queue slots.** Fill every slot with torrents
     that can never finish and the next \*arr grab sits in `queuedDL` behind them
     indefinitely — head-of-line blocking, not slowdown.
  3. **Radarr will not clean up after itself.** It maps qBittorrent's `error` state to
     **Warning, not Failed** (`errorMessage: "qBittorrent is reporting an error"`), so
     despite `removeFailedDownloads: true` it does **not** blacklist the release,
     re-search, or remove anything. No re-grab storm — but no timeout and no recovery
     either. It waits forever.

  Diagnose with `ssh lab-ciri 'df -h /mnt/torrents'` and qBittorrent's own log; **Beszel
  already alerts on this mount** (it fired correctly on 2026-09-02), so no Uptime Kuma
  monitor is needed for scratch free space.
- **A `file_read … error: I/O error` flood on `/data/downloads/complete` is not a servarr
  problem** — it is the media USB disk dropping off geralt's bus. Check
  `ssh lab-geralt 'dmesg -T | grep -c "USB disconnect"'` against geralt's uptime *before*
  suspecting anything in this stack (54 drops in 8 d 21 h at the 2026-09-02 reading). The
  005 auto-healer repairs each one in ~14 s, so the mount looks fine by the time you look.
  Two side effects worth knowing: the flood rotates qBittorrent's log hard (it rotates at
  64 KB and keeps *every* `.bak` — 1,301 files / 92 MB at diagnosis, on `/data`, which
  **is** in the nightly PBS job), and it destroys forensic history exactly when you want
  it. See [storage.md](../../../docs/storage.md#postscript-2026-09-02--the-link-fault-is-still-live-and-self-healing-hid-it).
- **Slow shared disk** — bandwidth is shared with Jellyfin reads. In qBittorrent cap the
  global rate and max active torrents so a big download can't starve a live transcode.
  Disk is **disposable** — a drop means re-download. *(Corrected 2026-07-29: this said
  "USB 2.0 ~40 MB/s". The drive has linked at SuperSpeed since 2026-07-22, so the
  USB-2.0 ceiling no longer applies and the 5400 rpm mechanism is the limit — but it has
  not been re-measured, so treat the throughput figure as unknown, not improved. See
  [storage.md](../../../docs/storage.md).)*
- **The USB bridge drops occasionally** (2026-07-26 23:31 mid-read) and is deliberately
  **not** mitigated at the driver level — a UAS kernel quirk was tried and reverted for
  causing boot hangs. What protects the stack is the guard chain below, not the hardware.
- **Proton dynamic port (handled by `qbit-port-sync`)**: Proton assigns a forwarded port and
  **rotates** it. The `qbit-port-sync` sidecar (in gluetun's netns) polls gluetun's control
  API every 30s and, on change, sets qBittorrent's listen port via
  `POST 127.0.0.1:8080/api/v2/app/setPreferences`. Two gluetun-v3.5 gotchas baked into the
  sidecar: (1) the endpoint is **`GET /v1/portforward`** — the old `/v1/openvpn/portforwarded`
  now 301-redirects there and busybox `wget` won't follow it; (2) it **never pushes `0`** —
  see the Proton PF note below. The POST is accepted unauthenticated **only** because it comes
  from localhost, so qBittorrent **must** have "Bypass authentication for clients on localhost"
  ON (step 6), else the sidecar logs a retry. Verify it took:
  ```bash
  ssh lab-ciri 'docker exec gluetun wget -qO- http://127.0.0.1:8000/v1/portforward; echo'   # {"port":NNNNN}
  # qBit's LIVE listen port — read the API, NOT qBittorrent.conf (Session\Port is only
  # flushed to the conf on shutdown, so the file reads empty/stale while running):
  ssh lab-ciri 'docker exec qbittorrent wget -qO- http://127.0.0.1:8080/api/v2/app/preferences | grep -o "\"listen_port\":[0-9]*"'   # should MATCH
  ssh lab-ciri 'docker logs --tail 5 qbit-port-sync'
  ```
- **Proton PF is intermittent (server-side)**: gluetun sometimes logs
  `ERROR [port forwarding] adding port mapping: … 10.2.0.1:5351: connection refused/timeout`
  and the forwarded port goes to **0** — the connected Proton server stopped honouring
  NAT-PMP. The sidecar rides this out (keeps qBit's last good port instead of zeroing it), and
  a fresh port is applied automatically once gluetun forwards one again. If it stays stuck at 0
  for long, reconnect onto a working PF server:
  ```bash
  ⚙️ ssh lab-ciri 'docker restart gluetun && sleep 8 && docker restart qbittorrent qbit-port-sync'
  ```
  (Restart **both** qBittorrent and the sidecar after gluetun. They join gluetun's netns by
  container *ID*, and `docker restart` keeps that ID while building a **fresh sandbox** — so
  every container still running from before is left holding the destroyed namespace.)
- **A gluetun-only restart strands *every* container in its netns** — corrected 2026-09-09.
  The 2026-07-29 note here used to say only qBittorrent needed the manual restart and that
  "the sidecar recovers on its own". That is wrong, and it cost an evening: recovering from
  the 2026-09-08 port-forwarding failure (case 6 in
  [`servarr-vpn-health.sh`](../../../scripts/monitoring/servarr-vpn-health.sh)) with
  `docker restart gluetun && … docker restart qbittorrent` brought port forwarding back
  (`41550`) while `qbit-port-sync` — untouched, `Up 6 days` — kept polling the dead
  namespace and never pushed the new port. Its symptom, from inside the sidecar:
  ```bash
  docker exec qbit-port-sync wget -qO- http://127.0.0.1:8000/v1/portforward
  # wget: can't connect to remote host (127.0.0.1): Connection refused
  ```
  qBittorrent was left listening on the stale `53196` — inbound peers still could not reach
  it, the very thing the restart was meant to fix. The divergence was surfaced by
  `servarr-vpn-health.sh`'s soft check 9 (forwarded port != qBit listen_port), which is the
  only check that looks at both numbers.
  The rule: **restart gluetun ⇒ restart qBittorrent *and* qbit-port-sync.** The health
  script's own failure message said this correctly all along. Since 2026-10-20 the rule is
  also applied by machine: `servarr-vpn-remediate.sh full` is exactly this sequence, with a
  wait on real state between steps
  ([scripts/monitoring/README.md](../../../scripts/monitoring/README.md#auto-fix-servarr-vpn-remediatesh-added-2026-10-20)).
  A **full stack, VM or host restart needs no manual step** and was verified self-healing on
  2026-07-27: `network_mode: service:gluetun` + `depends_on` make Docker start gluetun first
  so qBittorrent joins the *fresh* netns, and the sidecar's `last=""` resets so it re-pushes
  the current port on its first poll (≤30 s). Observed after that reboot: the sidecar set the
  port one minute in, unprompted, and gluetun's forwarded port matched qBit's live
  `listen_port` with `connection_status: connected`.
- **The sidecar's log timestamps are UTC, not IST**, despite `TZ=Asia/Kolkata` — `alpine:3.21`
  ships no `/usr/share/zoneinfo`, so the variable is silently ignored. Cosmetic, but it
  misleads during exactly the kind of forensics you'd be doing when reading those logs.
  Fix if it ever matters: `apk add --no-cache tzdata` in the sidecar command.
- **qBittorrent addressed as `gluetun`**: because it shares gluetun's network namespace it
  has no hostname of its own — always point the *arr at `gluetun:8080`, never `qbittorrent:8080`.
- **FlareSolverr** is only needed for Cloudflare-protected indexers; it's stateless (no
  media, no `/config`). If an indexer test fails with a Cloudflare/challenge error, tag it to
  route through the FlareSolverr proxy.
- **Audiobooks were dropped 2026-08-24**: Readarr was removed (EOL, can't auth to
  qBittorrent 5.x) and the replacement never happened. The half-built state — a routed
  but undeployed `books.kaermorhen.fyi` — cost more attention than the feature was
  worth, so the plan, its Caddy route and its DNS record were all retired.
