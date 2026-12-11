# book-sources — search, request, download books (ciri stack)

> **Storage since [proposal 019](../../../docs/proposals/019-nas-storage-expansion.md) (2026-12-11):**
> Shelfmark writes to **`/mnt/books/library`** (geralt `steel/books` over NFS,
> `fsid=104`; guarded bind), not `/data/books`. Backed up by restic (tag
> `books`), not PBS. `/data/books` below is history.

Two services on **ciri** (VM 150), live at `ciri:/data/stacks/book-sources/`:

| Service | Image | Port | Name |
|---|---|---|---|
| book-gluetun | `qmcgaw/gluetun:v3.41.3` | publishes **8084** | — |
| Shelfmark | `ghcr.io/calibrain/shelfmark:v1.8.0` | (via gluetun) | `book-sources.kaermorhen.fyi` |

The books flow end to end, with the [`books`](../books/README.md) stack:

```
  you ──► Shelfmark (book-sources.)   search Open Library / Hardcover, pick a release
             ║ netns
          book-gluetun ══► Proton VPN ══► Anna's Archive / LibGen mirrors
             ▼ writes Author/Title (Year).epub
          /data/books   (backed up nightly)
             ▼ read-only, folder watch
          Kavita (books.) ──OPDS──► Readest (iPhone/iPad) ──KOSync──► kosync (progress.)
```

`book-sources` rather than `shelfmark` for the hostname, following the lab's
function-naming precedent and the manga stack's `sources`: it's where books
come *from*; `books` is where you read them.

## Files

- `compose.yaml` — verbatim copy of the live file (scp'd from the VM after
  every change, per the mirror convention in `CLAUDE.md`)
- `.env.example` — placeholders; the real `.env` is `chmod 600` and VM-only

## Why Shelfmark

Readarr is dead (retired June 2025) and the Readarr-shaped successors
(Chaptarr, Bindery, LazyLibrarian) all search torrent or Usenet indexers.
**Public torrent indexers cover ebooks badly**, and the lab has no Usenet.
Shelfmark is the one tool with a **Seerr-like flow**: search a metadata
catalogue, click request, get a file. It also downloads **directly from
shadow-library mirrors** (Anna's Archive, LibGen, Z-Library, Welib), where the
books actually are. It is multi-user with admin approval of requests, should
anyone else ever use it.

Upstream status (README, 2026-12): "feature stable and maintained on a
best-effort basis", with bug and security fixes still shipping. v1.8.0 was
released 2026-12-01.

## Why its own stack and its own tunnel

- **Not inside `books`.** That stack promises that no VPN reconnect or
  `docker compose down` can take Kavita with it. Same reason manga and books
  were split.
- **Not servarr's or manga's gluetun.** Sharing a tunnel across compose
  projects needs `network_mode: container:…`, which Docker does not re-attach
  when gluetun is recreated, and `depends_on` doesn't cross projects (manga
  README, "VPN"). The third tunnel costs ~150 MB and one Proton device slot.
- **Gluetun, not Shelfmark's built-in WireGuard or Tor mode.** Those need
  `NET_ADMIN` inside the Shelfmark container. With gluetun, Shelfmark gets no
  extra capabilities, and the kill-switch is the lab's one well-known pattern.
- **Single-hop, no Secure Core.** Secure Core would work (no port forwarding
  needed, as with manga) but adds a European hop to every download. Flip it
  later with `SECURE_CORE_ONLY=on` if wanted.

## No torrents or Usenet (yet)

Shelfmark can also search through Prowlarr and send to qBittorrent. Left off
deliberately:
- public indexers have poor ebook coverage, so it would add little;
- Shelfmark lives inside its own tunnel with no LAN route. Reaching servarr's
  Prowlarr and qBittorrent would mean opening `FIREWALL_OUTBOUND_SUBNETS`,
  plus a shared download path for hardlinks. Worth it only if the direct
  sources prove thin.

## Where the files go

| Content | Path | In nightly PBS? |
|---|---|---|
| Downloaded books | `/data/books` (shared with Kavita) | **yes** |
| Shelfmark config, users, requests, mirror list | `./shelfmark` on `/data` | yes |
| In-flight downloads | `/tmp/shelfmark` inside the container | no, staging only |

Shelfmark is now **the writer** for `/data/books`; Kavita keeps its read-only
mount. Hand-added books (`rsync`) still work alongside. Ebooks are small, so
the nightly snapshot barely grows.

## Audiobooks: not yet

Shelfmark supports audiobooks, but none of its audiobook sources
(AudiobookBay, Prowlarr, IRC, Soulseek) is enabled here. With
`DESTINATION_AUDIOBOOK` unset they would land in `/data/books`, i.e. inside
Kavita and the backed-up disk. Before enabling any: add Audiobookshelf, give
audiobooks a path off `/data`, and set `DESTINATION_AUDIOBOOK`.

## Settings made in the UI (persisted in `./shelfmark`)

Env vars in `compose.yaml` only seed defaults; these are set in the first-run
wizard and Settings:

| Setting | Value | Why |
|---|---|---|
| Admin account | `<SHELFMARK_ADMIN_USER>` | `AUTH_METHOD=builtin` |
| Metadata provider | **Hardcover** (chosen 2026-12-07; the wizard's default) | Better editions, series and covers than Open Library. Free account; API key in `secrets.local.yaml` as `SHELFMARK_HARDCOVER_API_KEY`, stored by Shelfmark in `./shelfmark`. An expired key makes search return nothing, which looks like a broken mirror. Open Library (no key) is the fallback |
| Release sources | **Direct download only** | Prowlarr: no LAN route out of the tunnel (see "No torrents or Usenet"). AudiobookBay: audiobooks not yet. IRC: a possible later fallback |
| Direct download | **on** | the main source |
| Mirrors | Anna's Archive `annas-archive.gl` first; LibGen, Z-Library and Welib as fallbacks | `annas-archive.is` doesn't work (upstream README, checked 2026-08). Mirrors move; edit here, not in compose |
| Anna's Archive donator key | optional | faster downloads and fewer Cloudflare challenges |
| Output | Folder → `/books` | Kavita picks them up |

## Gotchas

- **Create the admin before login is enforced.** `AUTH_METHOD=builtin`
  requires an existing local admin, and Shelfmark never falls back to
  "none" by itself, so the first start shows a login no one can pass (hit
  2026-12-07). Bootstrap once with `AUTH_METHOD=none` (Deploy step 4).
- **PUID/PGID, not `user:`.** Shelfmark starts as root, prepares its own
  internal dirs for 13000, then drops to it (like the LinuxServer images).
  With `user: "13000:13000"` it crash-loops on first start:
  `Temporary directory is not writable in non-root mode: /tmp/shelfmark`,
  because the image bakes `/tmp/shelfmark` and `/var/log/shelfmark` as
  1000:1000. Hit on 2026-12-07.

- **`/data/books` must be owned 13000:13000.** It already is (books stack
  prerequisite). Shelfmark runs as that uid, so a root-owned subfolder from a
  hand `rsync` would make downloads into it fail.
- **Login works only over HTTPS** (`SESSION_COOKIE_SECURE=true`). On
  `http://<LAN_PREFIX>.150:8084` the login form just bounces. Set up Caddy and
  DNS *before* the first-run wizard.
- **Recreate `book-gluetun` and `shelfmark` together.** Same netns rule as
  servarr and manga: `docker compose up -d --force-recreate book-gluetun shelfmark`.
- **Slow searches through Caddy:** release search can take up to
  `RELEASE_SEARCH_TIMEOUT` (300 s). Caddy's `reverse_proxy` has no read
  timeout by default, so no 504s; don't add one below 300 s.
- **A healthy tunnel and a failing mirror look the same.** Test the tunnel
  first: `docker exec book-gluetun wget -qO- https://ipinfo.io/ip` must print
  a Proton IP. If it does, the mirror is the problem, so change mirrors.

## Deploy

**0. Proton:** create a new WireGuard configuration (third device slot); keep
the PrivateKey and Address.

**1. Files, data dir, `.env`** (from the repo checkout, then on ciri):

```sh
rsync -av configs/ciri/book-sources/ lab-ciri:/data/stacks/book-sources/
# on ciri
cd /data/stacks/book-sources
sudo install -d -o 13000 -g 13000 shelfmark
cp .env.example .env && chmod 600 .env   # then fill in the two WG values
stat -c '%U:%G %a' /data/books            # expect jaskier:jaskier 755
```

**2. Start:**

```sh
docker compose config -q
docker compose pull
docker compose up -d
docker compose ps                         # shelfmark healthy after ~90 s
docker exec book-gluetun wget -qO- https://ipinfo.io/ip   # a Proton IP, not home
curl -s http://localhost:8084/api/health
```

**3. Caddy and DNS.** On LXC 102, add the `@booksources` block from
[`configs/geralt/proxy/Caddyfile`](../../geralt/proxy/Caddyfile), validate and
reload as in [the proxy README](../../geralt/proxy/README.md). Append
`<LAN_PREFIX>.102 book-sources.kaermorhen.fyi` to pihole-1 `dns.hosts` and
force nebula-sync (same procedure as
[proposal 016](../../../docs/proposals/016-maintainerr.md)).

**4. Admin account, then settings.** Login is unenforced only for this
step, so keep it short:

```sh
cd /data/stacks/book-sources
SHELFMARK_AUTH_METHOD=none docker compose up -d shelfmark
```

At `https://book-sources.kaermorhen.fyi` → **Settings → Users**, create the
admin `<SHELFMARK_ADMIN_USER>` (a name you choose; record it in
`secrets.local.yaml`, the password in Vaultwarden). **Make sure the user is listed with role admin and a password before going
on**: on 2026-12-07 the first bootstrap saved no user at all. Nothing showed
it until a later recreate brought `builtin` back with an empty `users` table.
Then turn login back on:

```sh
docker compose up -d shelfmark
docker inspect shelfmark --format '{{range .Config.Env}}{{println .}}{{end}}' | grep AUTH_METHOD   # builtin
docker logs shelfmark 2>&1 | grep -i "no local admin"   # must print nothing after this start
```

Log in as the admin and make the settings from the table above.

**5. Verify:**

| # | Step | Pass |
|---|---|---|
| V1 | Open the bare port `http://<LAN_PREFIX>.150:8084` | login page, no access without credentials |
| V2 | Search a known title | catalogue results with covers (Hardcover) |
| V3 | Request it, choose an EPUB release | download completes; `docker logs shelfmark` shows no errors |
| V4 | `ls -ln "/data/books/<Author>/"` | `<Title> (<Year>).epub`, owner 13000, mode 644 |
| V5 | Kavita | the book appears without a manual scan. Needs folder watching on at the server **and** library level ([books README](../books/README.md#gotchas)); log shows `[LibraryWatcher] Watching /books` |
| V6 | Readest, refresh the home screen | the book appears (OPDS feed **All Books** with auto-sync, not On Deck); read it, progress syncs via kosync |
| V7 | `docker stop book-gluetun`, then try a search | Shelfmark has no network (kill-switch); the 8084 port stops answering. `docker compose up -d --force-recreate book-gluetun shelfmark` to recover |

**6. Afterwards:** Kuma monitor (see
[uptime-kuma.md](../../../docs/uptime-kuma.md)), recreate Homepage and dash
for the new tiles, and scp the live `compose.yaml` and Caddyfile back into
the repo (mirror rule).

## Upgrades

Tier 1 in [maintenance.md](../../../docs/maintenance.md) for Shelfmark,
tier 2 for book-gluetun. Read Shelfmark's release notes first: v1.8.0 alone
changed proxy handling and removed Debian Python from the image.
