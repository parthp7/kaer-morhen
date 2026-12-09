# Proposal 020 — Quality gates: 1080p by default, 4K only on request

**Status:** DEPLOYED 2026-12-09, phases 1–6 done; phase 7 batch 1 done (6 movies, 347.8 G → 56.4 G, −291 G), batch 2 in progress · **Host:** ciri (VM 150) · **Stack:** `servarr`
(adds one service, `recyclarr`) · **Files:** `configs/ciri/servarr/recyclarr/`

## 1. Why

Nothing in Radarr or Sonarr limits what gets downloaded. The
[2026-09-02 incident](../storage.md#incident-2026-09-02--torrent-scratch-exhausted-by-three-4k-remuxes)
was fixed only on the qBittorrent side (150 G scratch, 2 slots, preallocation).
A quality cap was declined at the time. On 2026-12-09 the user reversed that
and asked for gates.

### What is configured today (read-only API GETs, 2026-12-09)

| | Radarr 6.4.4 | Sonarr 4.0.20 |
|---|---|---|
| Profile Seerr sends requests to | **`Any`** | **`Any`** |
| What `Any` allows | CAM/TELESYNC … **Remux-2160p, BR-DISK** | SD … Bluray-1080p |
| Titles on `Any` | 17 of 28 movies | 8 of 11 series |
| Custom formats | **none** | **none** |
| Size max (MB/min) | 100 on 720p/1080p HDTV+WEB only; **none** on Bluray-1080p and up | 125–155 up to Bluray-1080p; **none** on Remux, most 2160p |
| Seerr server `isDefault` | false | false |

With no custom formats, Radarr ranks releases by quality position alone, and
`Remux-2160p` / `BR-DISK` sit at the top of `Any`. For a well-seeded movie, the
largest release is the one that wins. The library shows the result:

- 3 × Remux-2160p: 85.8 G, 74.2 G and 66.7 G
- 1 × **BR-DISK**: a raw `00000.m2ts`, 36 G
- 3 files of quality `Unknown`, up to 45.6 G (manual imports, outside every gate)

## 2. Decisions (user, 2026-12-09)

| Question | Decision |
|---|---|
| 4K at all? | **Opt-in only.** Normal requests must never consider 4K profiles |
| How 4K is requested | Per request in Seerr (profile override), not a second Radarr |
| 4K requested but nothing fits the cap | **(b) fall back to 1080p, upgrade to 2160p automatically when a release fits** |
| Tooling | **Recyclarr**, config in this repo |

### Why not Seerr's built-in "Request in 4K"

That button needs a **separate 4K Radarr instance**, flagged `is4k` in Seerr.
The 4K instance keeps a second copy of each movie with its own root folder and
queue. For a handful of titles that means more containers, more disk and more
scratch pressure, which is the opposite of the goal. A profile override on a
single instance keeps one copy per movie.

**How the gate works.** Seerr shows the quality-profile picker in the request
dialog only to users with the **Advanced Requests** permission. Everyone else,
and every normal request, gets the server's default profile.

## 3. Design

### Profiles

| Radarr profile | Allows (best first) | Upgrades | Used by |
|---|---|---|---|
| **Standard 1080p** (Seerr default) | Bluray-1080p · WEB 1080p · Bluray-720p · WEB 720p | **off** | every normal request + all existing titles |
| **4K opt-in** | Bluray-2160p · WEB 2160p · Bluray-1080p · WEB 1080p | **on, until Bluray-2160p** | only picked explicitly in Seerr |

| Sonarr profile | Allows | Upgrades |
|---|---|---|
| **Standard 1080p** (Seerr default) | Bluray/WEB/HDTV 1080p, then 720p | off |

**No profile allows** Remux-1080p, Remux-2160p, BR-DISK, HDTV-2160p, or anything
SD/CAM. They can't be grabbed automatically under any profile.

### Size limits (MB per minute of runtime; global per quality)

| | Radarr max | 120 min film | 170 min (longest in library) |
|---|---|---|---|
| 720p | 100 | 12 G | 17 G |
| 1080p | 130 | 15.6 G | 22 G |
| 2160p encodes | 250 | 30 G | **42.5 G** |

Sonarr: 720p 80, 1080p WEB/HDTV 100, Bluray-1080p 130. A 45 min episode is at
most about 5.9 G.

Minimums come from the TRaSH guide; they reject fake or mislabelled tiny
releases. The limits are global per quality, not per profile (Sonarr 4 and
Radarr both). That works here because only `4K opt-in` allows 2160p.

**Scratch check:** worst case is two 170-minute 4K grabs at once, 2 × 42.5 =
**85 G** on a 148 G disk, at 2 slots. Hand-sequencing ends.

**Follow-up (user, 2026-12-09):** `max_active_downloads` was raised from 2 to
**5**. Five 1080p grabs need at most 110 G, which fits. The disk only
overflows with two long 4K grabs plus three long 1080p grabs (151 G), and then
preallocation fails the torrent that doesn't fit at 0 %.

### Custom formats (hard rejects, score −10000 < min_format_score 0)

| Format | Standard 1080p | 4K opt-in | Sonarr |
|---|---|---|---|
| BR-DISK, LQ, LQ (Release Title), Extras, Upscaled | ✓ | ✓ | ✓ |
| 3D | ✓ | ✓ | (no Sonarr CF) |
| DV (w/o HDR fallback) | — | ✓ | — |

`DV (w/o HDR fallback)` blocks Dolby Vision profile 5. It has no HDR10 base
layer, so any client without DV shows wrong colours. DV profile 7 and 8 releases
carry an HDR10 base layer and are unaffected.

x265 (HD) is deliberately **not** scored: TRaSH scores it −10000 (their
"golden rule"), which would ban a lot of small 1080p releases. The size limits
already do the job here.

### Why Recyclarr, and how it is run

[Recyclarr](https://recyclarr.dev) syncs the profiles, custom formats and size
limits from `recyclarr.yml` into Radarr and Sonarr, using TRaSH Guides IDs.

- **Declarative and in the repo.** The UI can't drift: "if it's in your config,
  Recyclarr owns it", so a UI change to a managed item is reverted at the next
  sync. This also matters because Maintainerr already showed us UI fields
  resetting silently.
- **Version 9.0.0, pinned** (lab pinning policy; tags `9`, `9.0`, `9.0.0`
  exist on GHCR). v9 is a small server, not a cron job. It syncs on
  `server.schedule.cron` in `settings.yml` (04:30 IST daily), and the CLI runs
  through it with `docker compose exec`.
- **Needs `RECYCLARR_API_KEY`** (≥ 32 chars) or the server won't start. The
  API listens on 7982 inside the container; **no port is published**.
- Runs as `jaskier` (13000) like Maintainerr. It touches no media and talks
  only to `radarr:7878` and `sonarr:8989` on `servarr_net`.
- **Never deletes a quality profile.** It only creates and updates. Retiring
  the old built-ins is a manual step (§4 phase 5).
- An **invalid config stops the server at startup**. Under
  `restart: unless-stopped` that becomes a restart loop, so check
  `docker compose logs recyclarr` after every config edit.

**Files:**

- [`configs/ciri/servarr/recyclarr/recyclarr.yml`](../../configs/ciri/servarr/recyclarr/recyclarr.yml)
- [`settings.yml`](../../configs/ciri/servarr/recyclarr/settings.yml)

Both are in this worktree, ready to scp. API keys come from the stack `.env`
via `!env_var` and are never written into either file.

## 4. Plan

All modifying commands are run by the user; Claude verifies read-only.

### Phase 1 — `.env` + directory (on ciri)

```bash
cd /data/stacks/servarr
# Radarr/Sonarr keys: Settings → General → API Key (or <ApiKey> in each config.xml)
cat >> .env <<EOF

# --- Recyclarr (proposal 020) ---
RECYCLARR_API_KEY=$(openssl rand -hex 32)
RADARR_API_KEY=<radarr-api-key>
SONARR_API_KEY=<sonarr-api-key>
EOF
$EDITOR .env          # paste the two *arr keys
sudo install -d -o 13000 -g 13000 -m 750 recyclarr
```

`install -d` matters: if Docker creates the bind dir, it is owned by root, and
the rootless container (13000) can't write `state/`.

### Phase 2 — deploy (Mac → ciri)

```bash
# from the Mac, in this worktree
scp configs/ciri/servarr/recyclarr/{recyclarr.yml,settings.yml} lab-ciri:/data/stacks/servarr/recyclarr/
```

```bash
# on ciri
sudo chown 13000:13000 /data/stacks/servarr/recyclarr/*.yml
cd /data/stacks/servarr && cp compose.yaml compose.yaml.pre-020
$EDITOR compose.yaml   # add the service below, after maintainerr
docker compose config -q && docker compose up -d recyclarr
docker compose logs recyclarr | tail -30     # must show the server up, no config errors
```

```yaml
  # ---- Quality gates (proposal 020) -----------------------------------------
  # Syncs Radarr/Sonarr profiles, custom formats and size limits from
  # ./recyclarr/recyclarr.yml (mirrored in the repo). Rootless; no media, no
  # published port. "If it's in the config, Recyclarr owns it": edit the file,
  # not the *arr UI.
  recyclarr:
    image: ghcr.io/recyclarr/recyclarr:9.0.0
    container_name: recyclarr
    restart: unless-stopped
    user: "13000:13000"
    environment:
      TZ: Asia/Kolkata
      RECYCLARR_API_KEY: ${RECYCLARR_API_KEY:?set in .env}
      RADARR_API_KEY: ${RADARR_API_KEY:?set in .env}
      SONARR_API_KEY: ${SONARR_API_KEY:?set in .env}
    volumes:
      - ./recyclarr:/config
    networks:
      - servarr_net               # radarr:7878, sonarr:8989
```

### Phase 3 — preview, then sync (on ciri)

```bash
docker compose exec recyclarr recyclarr sync radarr --preview
docker compose exec recyclarr recyclarr sync sonarr --preview
```

Check the preview before syncing:

- Exactly two new Radarr profiles and one new Sonarr profile.
- The 7 + 5 custom formats.
- The size table matches §3.
- `language: Original` is accepted. It matches every current Radarr profile.

Then:

```bash
docker compose exec recyclarr recyclarr sync radarr
docker compose exec recyclarr recyclarr sync sonarr
```

First sync failed on both `Standard 1080p` profiles: *"Cutoff must be an
allowed quality or group"*. With upgrades off, Recyclarr leaves the cutoff
unset, and Radarr and Sonarr still validate it. Fixed by setting
`until_quality: Bluray-1080p`, which does nothing while upgrades are off.
The re-sync passed (2026-12-09).

**Verify (Claude, read-only API):**

- Profiles, CF scores and `qualitydefinition` maxes are as designed.
- In Radarr → Interactive Search on any 2160p-released movie, under
  `Standard 1080p`: Remux/2160p rows are rejected ("not wanted in profile"),
  oversized 1080p rows are rejected on size, and BR-DISK is rejected on score.

### Phase 4 — Seerr (UI, `:5055`)

1. Settings → Services → **Radarr** → edit: Quality Profile **Standard 1080p**,
   tick **Default Server**. Save.
2. Same for **Sonarr**.
3. Users → check every non-admin user: **Advanced Requests off** (the profile
   picker's gate). Your admin account has it implicitly.
4. Test, without submitting:
   - Open a movie request as admin. The dialog shows a profile dropdown with
     `Standard 1080p` preselected.
   - As a non-admin user (if any), there is no dropdown.

### Phase 5 — move titles off the old profiles, then delete them

1. Radarr → Movies → **Select Movies** → select all → Quality Profile
   **Standard 1080p** → Apply. This includes the 2160p titles, and it is safe:
   upgrades are off, so no file on disk is ever searched for or replaced.
2. Sonarr → Series → Select all → **Standard 1080p**.
3. Delete the old built-ins: `Any`, `SD`, `HD-720p`, `HD-1080p`, `Ultra-HD`,
   `HD - 720p/1080p` (Radarr) and the same names in Sonarr. They would
   otherwise appear in the Seerr dropdown, and "normal requests should not
   consider those profiles at all."
   - The *arr won't delete a profile that is still assigned. Check
     Maintainerr's rules and lists don't reference one first; its rules key on
     watch data, not profiles (016).
4. **Never bulk-assign `4K opt-in`.** Its upgrades are on. On a title whose
   file isn't in the profile (a Remux-2160p, say), Radarr would search for a
   "better" allowed release and re-download it.

### Phase 6 — docs + mirror (after verify)

- scp the live `compose.yaml` back. Add `RECYCLARR_API_KEY` / `RADARR_API_KEY` /
  `SONARR_API_KEY` placeholders to `.env.example`.
- servarr README:
  - services table row.
  - Replace the "cap was **declined deliberately**" paragraph with a "Quality
    gates" section: profiles, limits, how to request 4K, the edit-the-file rule.
  - Add `./recyclarr` to the backups line.
- `docs/storage.md`: a follow-up line on the 2026-09-02 incident.
- No Homepage/dash tile. Recyclarr has no UI, and its logs are in Dozzle.

### Verification (Claude, read-only API, 2026-12-09) ✓

- Radarr has only `Standard 1080p` (id 8) and `4K opt-in` (id 7). Sonarr has
  only `Standard 1080p` (id 7).
- All 28 movies, all 5 Radarr Collections and all 11 series are on Standard.
  - Radarr kept `Any` and `HD - 720p/1080p` undeletable until its
    **Collections** were moved too.
- Seerr: both servers point at `Standard 1080p` with `isDefault: true`.
- Interactive Search on Crime 101 (48 releases, nothing grabbed):
  - Remux-2160p: "not wanted in profile".
  - YTS/LAMA: LQ −10000.
  - TELESYNC: not wanted.
  - A 2.8 G "Bluray-1080p": below the size minimum.
  - Every valid 1080p: "Existing file and the Quality profile does not allow
    upgrades". The existing file is safe.
- **Seerr user #4 has Manage Requests**, which shows the profile picker just
  like Advanced Requests does. Left as is; it's the user's call.

### Phase 7 — replace the oversized files with 1080p (user, UI)

13 files are a Remux, a BR-DISK, 2160p or over 15 G. The 1 G GTA VI trailer is
left alone. That leaves 12 to replace, **482.8 G** in total.

- Every one has **link count 1**: the 016 seeding policy already removed the
  torrents. Replacing them frees the space straight away, but there is no
  second copy while a replacement downloads.
- A release search on 2026-12-09 found gate-passing 1080p releases for all 12.
  The best picks total about 136 G, so roughly **345 G** comes back.

| id | Movie | Now | Best passing release |
|---|---|---|---|
| 24 | Crime 101 | 85.8 G Remux-2160p | Bluray-1080p 11.3 G |
| 26 | 28 Years Later: The Bone Temple | 74.2 G Remux-2160p | Bluray-1080p 9.8 G |
| 25 | Minions & Monsters | 66.7 G Remux-2160p | Bluray-1080p 6.1 G |
| 27 | Send Help | 45.6 G Unknown (2160p) | Bluray-1080p 13.3 G |
| 12 | Troy | 39.5 G Bluray-2160p | Bluray-1080p 17.0 G |
| 18 | Rush | 36.0 G BR-DISK | Bluray-1080p 13.8 G (**1 seed**: pick by hand) |
| 2 | Mystic River | 26.9 G Bluray-2160p (upscaled) | Bluray-1080p 11.9 G |
| 11 | Passengers | 26.5 G Unknown (2160p) | Bluray-1080p 7.3 G |
| 23 | Timecrimes | 22.2 G Bluray-2160p | Bluray-1080p 12.2 G |
| 5 | K-PAX | 20.6 G Remux-1080p | Bluray-1080p 16.0 G (**3 seeds**: pick by hand) |
| 29 | Moon | 19.9 G Unknown (2160p) | Bluray-1080p 7.8 G |
| 22 | Bridge to Terabithia | 18.9 G Remux-1080p | Bluray-1080p 9.3 G |

**Method.**

1. Delete the movie's file in Radarr. The movie stays monitored, and Radarr
   isn't set to unmonitor it on delete.
2. Search. With no file on disk, the gates choose the release.
3. Do it in two batches of 6 so the 141 G scratch never holds more than about
   80 G.

**Batch 1 done (2026-12-10, verified):**

| Movie | Before | After |
|---|---|---|
| Crime 101 | 85.8 G | 8.1 G |
| 28 Years Later: The Bone Temple | 74.2 G | 9.8 G |
| Minions & Monsters | 66.7 G | 6.1 G |
| Send Help | 45.6 G | 13.3 G |
| Troy (Director's Cut kept) | 39.5 G | 12.9 G |
| Rush | 36.0 G | 6.2 G |

- All six are Bluray-1080p with link count 2 (hardlinked to the seeding torrent).
- `/mnt/media` went from 88 % to 58 % used.
- What looked like dead "0 seeder" picks were queued torrents: qBit shows
  0 seeds until a torrent starts. At search time they had 20–86 seeders.

**Caveat:** Jellyfin may treat a file with a new name as a new item, in which
case watched state for that movie is lost.

## 5. Escape hatches and limits

- **Too strict for one title** (an old film that only exists as a remux or a
  huge encode): Radarr → Interactive Search lists rejected releases with the
  reason, and a manual grab overrides the gate. It's a deliberate, one-off act.
- **4K fallback costs one extra download.** A `4K opt-in` movie grabbed at
  1080p is re-downloaded at 2160p later (≤ 42.5 G).
  - Radarr has no Recycle Bin set (`recycleBin: ''`, checked 2026-12-09), so
    the replaced 1080p library file is deleted. Nothing is lost: it is a
    hardlink, and the torrent's copy stays.
  - Its torrent keeps seeding until the 016 limits (ratio 2.0 / 14 days)
    remove it, so for up to two weeks both copies use disk.
- **`Unknown`-quality manual imports bypass everything.** The gates act on
  grabs, not on files you import by hand.
- **Existing big files stay.** 3 × Remux-2160p, the BR-DISK and the
  other 2160p encodes (the nine largest files total ~420 G) are untouched. Reclaiming them is a separate
  call: Maintainerr, or a deliberate replace.

## 6. Rollback

```bash
cd /data/stacks/servarr
docker compose stop recyclarr && docker compose rm -f recyclarr
cp compose.yaml.pre-020 compose.yaml
```

Recyclarr leaves everything it created in place. To return to the old
behaviour:

1. Recreate `Any` in the UI and point Seerr at it.
2. Raise or clear the limits in Settings → Quality.

Nothing in the media tree is touched at any point.

## 7. Risks

| Risk | Mitigation |
|---|---|
| Limits too tight → titles stay missing | Interactive-search override; raise the limit in `recyclarr.yml` and re-sync |
| Someone edits a profile in the UI and it silently reverts | Header comment in `recyclarr.yml`; README rule. Expected behaviour, not a bug |
| Bad YAML → restart loop | `--preview` before every sync; `docker compose logs`; Dozzle |
| TRaSH renames or retires a CF | IDs are stable by design; a missing ID fails the sync loudly |
| Advanced Requests granted to a family user later | They'd see the picker, including `4K opt-in`. Accepted: still 4K-capped, never Remux |

