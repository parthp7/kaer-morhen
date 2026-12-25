# Proposal 016 — Maintainerr: library cleanup that actually frees space

**Status:** DEPLOYED 2026-11-18, phases 0–5 done. **Both rules delete
automatically** 30 days after an item enters its collection (intended, user
2026-12-25) · **Host:** ciri (VM 150) · **Stack:** `servarr` (jellyfin untouched)

**Open items:**
- [x] Both actions are delete (`arrAction: 0`, checked 2026-12-25). First run
  2026-12-18 00:00: *The Boy and the Beast*, *The Invite*, South Park S1 + S2.
- [x] South Park S1/S2 were tracked: Sonarr removed all 31 files and
  unmonitored both seasons.
- [x] Caddy mirror: the `@maintainerr` block was added to
  `configs/geralt/proxy/Caddyfile` on 2026-11-28, after `caddy-move` merged.
  The masked live file diffs clean against it. `docs/network.md` no longer
  carries a service count, so nothing to update there.
- [ ] Homepage tile → `worktree-UI`'s `services.yaml`, once that branch
  merges. Live already has it; the built file is in proposal §4 phase 4.

## 1. Why

`/mnt/media` is **91 % full** (827 G used, 90 G free, measured 2026-11-17).
Nothing ever leaves the library: there is no rule for "watched and forgotten",
and qBittorrent seeds forever.

Maintainerr adds rule-based cleanup over Jellyfin watch data and Seerr requests,
with a "Leaving Soon" collection in Jellyfin as a grace period before anything
is deleted. Upstream: <https://github.com/Maintainerr/Maintainerr>, latest stable
**v3.32.0** (2026-11-05), native Jellyfin support (no Plex/Tautulli needed).

## 2. The finding that shapes the plan — hardlinks × infinite seeding

Measured read-only on ciri, 2026-11-17:

| | |
|---|---|
| `downloads/complete` | 822 G |
| `library/` **on top of** that (du counts a hardlinked inode once) | ~5 G |
| qBit `max_ratio_enabled` / `max_seeding_time_enabled` / `max_inactive_seeding_time_enabled` | all `false` |
| Files in `complete/` with link count 1 (no library twin), >100 MB | 101 files, **51.4 GiB** |

Almost every library file is a hardlink to a still-seeding torrent (the
[hardlink contract](../../configs/ciri/servarr/README.md#the-hardlink-contract-why-its-built-this-way)).
Deleting it through Radarr/Sonarr removes **one link of two — 0 bytes freed**.
Maintainerr alone would reclaim nothing. The torrent side must go too, so a
seeding policy is a prerequisite, not an extra.

## 3. Decisions (user, 2026-11-17)

| Question | Decision |
|---|---|
| Seeding limit | **ratio 2.0 or 14 days**, whichever first → Stop; *arr remove |
| The 51 GiB of torrent-only files | **Review now** (§4 phase 0) |
| Sakamoto Days, Widows Bay (not in library) | **Import both** |
| Hostname | **`maintainerr.kaermorhen.fyi` now** |
| Jellyfin ↔ servarr networking | **No change.** Stacks and networks stay separate; Maintainerr uses `http://<CIRI_IP>:8096` like Seerr (2026-11-18) |

### Why no shared network, and no merged stack

Two options were considered and dropped:

- **Merging Jellyfin into the servarr compose file.** The lab already decided
  against this shape once: `books` is kept out of the `manga` VPN stack so that
  a `docker compose down` on one can't take the other with it. A merged file
  would also bounce Jellyfin on every arr upgrade pass.
- **A shared external network `media_net`.** This would let Seerr and
  Maintainerr reach `http://jellyfin:8096` by name. It was dropped because
  name-based access wasn't worth a hand-created network that needs recreating
  after a VM rebuild, plus recreating Jellyfin once.

Jellyfin publishes `:8096` on ciri anyway, and Seerr has always reached it by
IP. Maintainerr does the same, so the jellyfin stack is not touched at all.

## 4. Plan

All modifying commands are run by the user; Claude verifies read-only.

### Phase 0 — torrent-only file review (BEFORE the seeding policy)

Must precede phase 1: once share limits are on, the *arr start removing torrents.

| Torrent folder | Size | Finding | Action |
|---|---|---|---|
| `South.Park.S02.1080p.BluRay.x264-SHORTBREHD[rartv]` | 19.6 GiB | library has S02 from another release ("Joy" x265) | remove torrent + data in qBit |
| `South.Park.S01.1080p.Bluray.AV1.Opus.AV1D` | 1.9 GiB | library has S01 (SHORTBREHD) | remove torrent + data |
| `Rush.2013…CHDBits [PublicHD]` (BDMV) | 10.3 GiB | disc structure, unimportable; `movies/Rush (2013)` exists | confirm library copy plays, then remove |
| `[neoDESU] Sakamoto Days [Season 1]…` | 7.5 GiB | not in library | ~~import~~ — couldn't be added in Sonarr; **removed instead** 2026-11-18 (re-request via Seerr if wanted) |
| `Widows.Bay.S01.1080p.WEBRip…NeoNoir` | 5.3 GiB | not in library | ~~import~~ — **removed instead** 2026-11-18 |

**qBit display names ≠ folder names.** Searching qBit for the folder name
finds nothing; the torrents are listed as:

| qBit name (search for this) | Category | Content path | Size |
|---|---|---|---|
| `South.Park.S02.1080p.BluRay.x264-SHORTBREHD [S02 Two]` | tv-sonarr | `…SHORTBREHD[rartv]` | 19.7 GiB — whole torrent orphaned |
| `South.Park.S01.1080p.Bluray.AV1.Opus.AV1D` | tv-sonarr | same name | 1.9 GiB — whole torrent orphaned |
| `Rush.2013.BluRay.1080p.AVC.DTS-HD.MA.5.1-CHDBits [PublicHD]` | radarr | same name | 44.1 GiB, of which ~10.3 GiB orphaned; the rest is the hardlinked library copy, which survives |

**Do not** remove `South.Park.S01.1080p.BluRay.x264-SHORTBREHD [S01 One]`: its
files are the S01 episodes in the library (same `[rartv]`-style folder name,
different torrent).

**Phase 0 DONE 2026-11-18:** all five removed (two shows, two South Park
torrents, Rush). `/mnt/media` **827 G → 782 G used (91 % → 86 %, 135 G free)**,
45 G reclaimed. Verified read-only: the Rush library file is intact and now has
link count 1, and qBit is down from 91 to 88 torrents. What's left with no
library copy is 16 files / 6.7 GiB, all featurettes or samples of torrents
whose main files are imported. Phase 1 clears those.
| Featurettes / samples (5 folders) | 6.6 GiB | extras of torrents whose main files are imported | none — leave with their torrent in phase 1 |

Expected immediate reclaim: **~31.8 GiB**. Imports are hardlinks, so they free
nothing until their torrents stop seeding.

Side note: `library/tv/South Park` has no season folders and mixed naming
(hand-imported). Worth a Sonarr rename/reorganise later; out of scope here.

### Phase 1 — seeding policy

1. **qBittorrent** → Options → BitTorrent → Seeding Limits:
   ratio **2.0**, seeding time **20160 min**, action **Stop torrent**.
2. **Sonarr** and **Radarr** → Settings → Download Clients → qBittorrent:
   **Remove Completed = on**. They remove a torrent + its `complete/` copy once
   qBit has stopped it *and* it was imported. The library link survives.

Expect a burst on day one: nearly every torrent is >14 days old, so most stop
and are removed within minutes. Library is untouched. Torrents not grabbed by
an *arr (manual adds) stay stopped until removed by hand.

Public indexers only (1337x, TPB) — no tracker ratio obligations.

**Applied 2026-11-18 and checked read-only.** Prefs are correct (`max_ratio` 2,
`max_seeding_time` 20160, `max_ratio_act` 0). The *arr removed 11 torrents in
the first minutes (88 → 77, 782 G → 777 G). Sonarr v4 has no per-client
"Remove Failed" checkbox; Radarr's was already ticked. Two gaps found:

1. **Force-started torrents ignore share limits.** qBit skips forced torrents
   when it enforces limits. Six were force-started (5× *Stuart Fails to Save
   the Universe*, *The Invite*), at ratio 84–188 after 86 days. Fix: set them
   back to normal Start.
2. **Queued torrents never reach 14 days.** qBit counts `seeding_time` only
   while a torrent is *active*. `queueing_enabled` with `max_active_uploads` 3
   and `max_active_torrents` 5 left 65 torrents (445 GiB, some added 07-25)
   `queuedUP`, with at most 1.7 days of seeding time each. They would hit
   neither limit for months. Fix: `max_active_uploads` and `max_active_torrents`
   → unlimited (-1), keeping **`max_active_downloads` = 2** because it protects
   the scratch disk (see servarr README). Bandwidth stays capped by the existing
   global `up_limit` (950 KiB/s), so more active seeders don't saturate the uplink.
   *Not* "don't count slow torrents": that flag also exempts stalled downloads,
   which would break the downloads=2 guard.

Three `stoppedUP` torrents (Rick and Morty S09E04/E09, 28 Years Later REMUX)
sit below both limits, so they were stopped by hand. The *arr won't remove them
until they reach a limit. The user removed them by hand.

**Phase 1 DONE 2026-11-18**, checked read-only: forced torrents are back to
normal start (0 forced), `max_active_uploads`/`max_active_torrents` -1,
downloads still 2. The user set `up_limit` to 5000 KiB/s, then lowered it to **2000 KiB/s
(about 16 Mbit/s)**. qBit's unit is KiB/s, so 1 Mbit/s ≈ 122 KiB/s. Result: 68 torrents, none queued (53 `stalledUP`, 15
`uploading`). Disk stayed at 777 G, as expected: the removed torrents' files
are hardlinked into the library.

Verify: qBit prefs via API (`max_ratio`=2, `max_seeding_time`=20160,
`max_ratio_act`=0), torrent count drops, `find downloads/complete -links 1`
stays near zero, `df` unchanged (correct — space comes in phase 3).

### Phase 2 — Maintainerr

Only the servarr stack changes; the jellyfin stack is untouched. The live
servarr `compose.yaml` was checked identical to `main` on 2026-11-18, so the
repo version can replace it.

```bash
# from the Mac, in this worktree
ssh lab-ciri 'cp /data/stacks/servarr/compose.yaml /data/stacks/servarr/compose.yaml.pre-016'
scp configs/ciri/servarr/compose.yaml lab-ciri:/data/stacks/servarr/compose.yaml
# on ciri
mkdir -p /data/stacks/servarr/maintainerr
sudo chown 13000:13000 /data/stacks/servarr/maintainerr
cd /data/stacks/servarr && docker compose config -q && docker compose up -d   # only creates maintainerr
```

**Deployed 2026-11-18 01:20 IST**, checked read-only:
- The live servarr `compose.yaml` matches the repo (md5). The jellyfin one
  matches `main` again, after an early `media_net` copy was rolled back from
  `.pre-016`.
- `maintainerr` is `Up (healthy)` on 3.32.0 as uid/gid 13000. Its only mount
  is `/data/stacks/servarr/maintainerr → /opt/data`, now holding
  `maintainerr.sqlite`. It is only on `servarr_servarr_net`.
- No other container was recreated.
- From inside the container: `sonarr:8989/ping`, `radarr:7878/ping`,
  `seerr:5055/api/v1/status` and `<CIRI_IP>:8096/health` all return 200.
- Startup logs have no errors and no x86-64-v2 warning.
- Health endpoint for Kuma: `/api/health/ready` → `{"status":"ok",…,"database":"ok"}`.
  This is the image's own Docker healthcheck, and it also pings the database.

Maintainerr web setup (`http://<CIRI_IP>:6246`):

| Setting | Value |
|---|---|
| Media server | Jellyfin, `http://<CIRI_IP>:8096`, dedicated API key named `maintainerr` |
| Sonarr | `http://sonarr:8989` + API key |
| Radarr | `http://radarr:7878` + API key |
| Seerr | `http://seerr:5055` + API key |

Compose shape (see `configs/ciri/servarr/compose.yaml`): pinned
`ghcr.io/maintainerr/maintainerr:3.32.0`, `user: 13000:13000`,
`./maintainerr:/opt/data`, port 6246, `TZ`, on `servarr_net`,
**no media mount and no media guard** — it never touches files itself.
ciri's CPU has AVX2 (≥ x86-64-v2), so poster overlays work.

### Phase 3 — rules, safe first

**Connected 2026-11-18:** Jellyfin (by IP), Sonarr, Radarr and Seerr all pass
their connection tests.

**Exclusion tag (Sonarr/Radarr server cards):** turn on both *Tag excluded
content* and *Remove tag on un-exclude*, with the label `maintainerr-keep`.
From the v3.32.0 source (`servarr-tag.service.ts`, `arrTag.ts`), the tag only
goes one way, Maintainerr → *arr. Exclusions themselves live in Maintainerr's
DB, so the tag just makes "kept" items visible and filterable in Sonarr/Radarr.
Without *remove on un-exclude*, stale tags would claim items are protected
when they aren't. **The label must be new and unused:** *arr tags also bind
indexers, download clients and release/delay profiles, so reusing an existing
tag would silently change how those items are grabbed.

1. Start rules with action **Do nothing** (collection only), *Take action after
   days* = 30, *Show the collection on the Jellyfin home screen* on. Property
   names are as they appear in v3.32.0:

   **Group "Movies — watched, gone stale"**: Movies library, Radarr

   | | Property | Operator | Value |
   |---|---|---|---|
   | | Jellyfin · Times viewed | Bigger | 0 |
   | AND | Jellyfin · Last view date | Before | 90 days ago |
   | AND | Jellyfin · [list] Favorited by (username) | Count equals | 0 |

   **Group "TV seasons — finished, gone stale"**: TV library, type
   **Seasons** (changed from whole shows at the user's request, 2026-11-18), Sonarr

   | | Property | Operator | Value |
   |---|---|---|---|
   | | Jellyfin · [list] Users that watched every episode | Count bigger | 0 |
   | AND | Jellyfin · Newest episode view date | Before | 180 days ago |
   | AND | Sonarr · Is (part of) latest aired/airing season | Equals | false |
   | AND | Jellyfin · [list] Favorited by (username) (incl. parents) | Count equals | 0 |

   - All four properties support seasons in v3.32.0 (`showType` includes `season`).
   - "Show ended" was dropped. Working season by season, old fully watched
     seasons of *continuing* shows are fair game too. The latest/airing season
     is protected instead.
   - "Watched every episode" replaces "watched episodes > 0", so a
     half-watched season never matches.
   - "(incl. parents)": favouriting the show protects all its seasons.

   - Unwatched items are deliberately **never** matched in this first cut.
   - The planned "not requested in Seerr in last 30 days" condition was
     dropped. Items never requested have no request date, and in an AND chain
     that risks matching nothing. It's also redundant: something watched more
     than 90 days ago can't have been requested in the last 30.
   - A favourite in Jellyfin acts as a keep flag. Manual exclusions in
     Maintainerr cover everything else.
   **Gotcha found 2026-11-18. The first save came out as DELETE, not Do nothing.**
   Both groups were stored with `arrAction: 0`, which is `ServarrAction.DELETE`
   (`packages/contracts/src/collections/servarr-action.ts`). In the v3.32.0 UI,
   choosing or changing the Radarr/Sonarr server calls
   `updateArrOption(ServarrAction.DELETE)` and resets the action, and the
   default on save is DELETE too. **Select the server first, then set the
   action last**, and confirm afterwards that `GET /api/collections` shows
   `arrAction: 4` (DO_NOTHING). No harm was done: the rules had never run, both
   collections were empty, and the action only fires 30 days after an item
   enters a collection.

   The saved "Before" values also differed from the plan: movies 5184000 s =
   **60 days** (plan 90), seasons 2592000 s = **30 days** (plan 180). The
   schedule is `rules_handler_job_cron` `0 0-23/8 * * *` and
   `collection_handler_job_cron` `0 0-23/12 * * *`.

   **First run, 2026-11-18 01:48 IST**, after the fix. Both groups show
   `arrAction: 4` (Do nothing). The user kept **60 days** for movies and
   **30 days** for seasons. Jellyfin watch state comes from 3 users. Both
   collections were synced to Jellyfin.

   | Collection | Item | Size | Last viewed | Library link count |
   |---|---|---|---|---|
   | Movies | The Boy and the Beast (2015) | 1.3 GiB | 2026-08-26 | 2 (still seeding) |
   | Movies | The Invite (2026) | 2.0 GiB | 2026-09-03 | 1 (torrent removed in phase 1) |
   | Seasons | South Park S1 | 14.2 GiB | — | 2 (31 S1+S2 files, all still seeding) |
   | Seasons | South Park S2 | 3.0 GiB | — | 2 |

   Total 20.6 GiB. Only The Invite would free space today. The 30-day grace is
   longer than the 14-day seed limit, so the other torrents should be gone by
   the time the action fires, and the full 20.6 GiB comes back.

   Open question before switching to delete: `tv/South Park` was hand-imported
   (no season folders, mixed naming). Confirm in Sonarr that S1/S2 show their
   episode files as present. If Sonarr doesn't track them, "Unmonitor and
   delete season" would leave the files on disk.

2. Review the "Leaving Soon" collection for one cycle.
3. Switch the action to **Unmonitor and delete files** for movies and
   **Unmonitor and delete season** for seasons, and turn on
   *Force delete Seerr request* so the title can be requested again.
   Use the season action **without** "+ delete show if empty": removing the show
   from Sonarr would stop it grabbing future seasons of a continuing show.
4. Measure `df /mnt/media` before/after the first real deletion.

### Phase 4 — hostname + visibility

- **DNS:** add `maintainerr.kaermorhen.fyi` → proxy to pihole-1 `dns.hosts`
  (read-modify-write, as in proposal 015 §7); nebula-sync carries it to pihole-2.
  Checked 2026-11-17: the name does not resolve yet (no wildcard record).
- **Caddy** (live on geralt LXC 102): new host block → `<LAN_PREFIX>.150:6246`.
  The repo mirror lands **after** the `worktree-caddy-move` branch is merged
  (it holds `configs/geralt/proxy/`), to avoid a conflict with the move.
  Maintainerr has no login, acceptable because `*.kaermorhen.fyi` is LAN +
  tailnet only.
- **Uptime Kuma** (LXC 104 on geralt): HTTP-Keyword monitor
  `http://<LAN_PREFIX>.150:6246/api/health/ready` with keyword `"database":"ok"`,
  parent group `media-stack`.
- **Homepage:** a `maintainerr` widget tile under Services → Media, after
  Seerr. The widget exists in Homepage v2.7.0 (`src/widgets/maintainerr`). It
  reads `/api/storage-metrics` and needs no API key.

**Repo mirrors are deferred: two unmerged branches own these files.** Checked
2026-11-18:
- The live Homepage `services.yaml` matches `worktree-UI` (md5), not `main`.
  The UI overhaul nested everything under Performance / Health / Services.
  Copying `main`'s file to ciri would undo that overhaul.
- The live Caddyfile's mirror is `configs/geralt/proxy/Caddyfile` on
  `worktree-caddy-move`.

Both changes therefore go to the live systems only. The mirrors are added on
top of those branches once they are merged.

Changes as applied:

```caddyfile
# Caddyfile (102), after @bazarr in the *arr section
	@maintainerr host maintainerr.kaermorhen.fyi
	handle @maintainerr {
		# No built-in login (proposal 016) — fine only because nothing here
		# listens to the internet; LAN + tailnet only.
		reverse_proxy <LAN_PREFIX>.150:6246
	}
```

```yaml
# services.yaml, under Services → Media, after Seerr
        - Maintainerr:
            icon: maintainerr.png
            href: https://maintainerr.kaermorhen.fyi
            description: library cleanup — "Leaving Soon" collections
            server: ciri
            container: maintainerr
            widget:
              type: maintainerr
              url: http://{{HOMEPAGE_VAR_LAN_PREFIX}}.150:6246
              fields: ["itemsHandled", "moviesHandled", "seasonsHandled", "reclaimable"]
```

DNS: append `<LAN_PREFIX>.102 maintainerr.kaermorhen.fyi` to pihole-1
`dns.hosts` (46 → 47 records; dry-run against a saved copy confirmed the
pipeline), then force nebula-sync.

**DNS, Caddy and Kuma done 2026-11-18**, checked read-only:
- `maintainerr.kaermorhen.fyi` resolves to `.102` on both pihole-1 and
  pihole-2.
- `https://maintainerr.kaermorhen.fyi/` returns 200 with a valid wildcard
  certificate, and `/api/health/ready` returns `"database":"ok"` through the
  proxy.
- Caddy has no warnings in the last 30 min, and
  `journalctl -u caddy | grep -c CF_API_TOKEN` = 0.

For Homepage, the new `services.yaml` was built from a fresh copy of the live
file (`worktree-UI` layout). The only change is the inserted tile. Ruby's YAML
parser confirms Media now ends `… Seerr, Maintainerr`.

**Homepage done 2026-11-18:** the live `services.yaml` is byte-identical to
the built file (md5). From inside the homepage container,
`/api/storage-metrics` answers with data. The tile itself is behind Homepage's
login, so it was checked by eye.

### Phase 5 — docs (DONE 2026-11-18)

servarr README (services table, Seeding policy section, why Maintainerr has no
media mount, Jellyfin reached by IP),
[uptime-kuma.md](../uptime-kuma.md), [storage.md](../storage.md) (reclaim
numbers), [network.md](../network.md) (new hostname).

## 5. Rollback

- Maintainerr: `docker compose stop maintainerr`. Deletions are not reversible —
  hence collection-only first.
- Seeding policy: untick the limits / Remove Completed. Torrents already removed
  stay removed (library copies are unaffected).
- Compose: restore `compose.yaml.pre-016`, then `docker compose up -d --remove-orphans`.

## 6. Risks

| Risk | Mitigation |
|---|---|
| Rule too broad deletes something wanted | collection-only cycle first; exclusions; 30-day visible grace |
| Remove Completed deletes an un-imported torrent | *arr only remove what they imported; phase 0 runs first |
| ciri's LAN IP changes | the same IP is already hardcoded for Seerr→Jellyfin; VMID = last octet, static |
