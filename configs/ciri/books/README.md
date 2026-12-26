# books — EPUB library, reader and progress sync (ciri stack)

> **Storage since [proposal 019](../../../docs/proposals/019-nas-storage-expansion.md) (2026-12-11):**
> the library lives on geralt's **`steel/books`**, NFS (`fsid=104`) at
> `/mnt/books`, files under `library/`; Kavita binds `/mnt/books/library`
> read-only with the missing-mount guard. It left ciri's `/data`, so PBS no
> longer covers it — the restic job on geralt backs it up (tag `books`) to
> drive B. `/data/books` below is history (deleted 2026-12-26).

Two services on **ciri** (VM 150), live at `ciri:/data/stacks/books/`:

| Service | Image | Port | Name |
|---|---|---|---|
| Kavita | `lscr.io/linuxserver/kavita:version-v0.9.1.4` | **5000** | `books.kaermorhen.fyi` |
| kosync | `ghcr.io/jberlyn/kosync-dotnet:v1.6.0` | **7200** | `progress.kaermorhen.fyi` |

```
  Readest (iPhone / iPad)
     ├─ OPDS: browse + download EPUBs ──► Kavita   books.kaermorhen.fyi
     └─ KOSync: reading position ───────► kosync   progress.kaermorhen.fyi
```

Books are fetched by the [`book-sources`](../book-sources/README.md) stack
(Shelfmark). Manga lives in the separate [`manga`](../manga/README.md) stack. Design and
rationale: [proposal 011](../../../docs/proposals/011-manga-and-ebook-reading.md).

## Files

- `compose.yaml` — verbatim copy of the live file (scp'd from the VM after
  every change, per the mirror convention in `CLAUDE.md`)
- `.env.example` — placeholders; the real `.env` is `chmod 600` and VM-only.
  Its one secret is the kosync admin password. Kavita's admin account is made
  in the web UI

## Why a separate stack, not a second service in `manga`

Two reasons, both structural rather than cosmetic. Books and manga are read in
different modes and the user wants them apart — separate URL, separate app
entry, no manga in the book app. And a gluetun reconnect, a Suwayomi restart
or a full `docker compose down` on the manga stack must not be able to take
the book server with it.

## Why Kavita and not Komga or Calibre-Web-Automated

**Komga's EPUB support is built around Kobo sync**, which does nothing for an
iPhone. **Calibre-Web-Automated is the better *manager* by a distance** —
auto-ingest, format conversion, metadata fetching, send-to-Kindle, KOReader
sync — but its only offline path to iOS is OPDS, and **OPDS hands over a file
rather than streaming pages, so reading position stays on the phone and never
returns to the server.** That fails the one hard requirement here: downloading
before travel and resuming afterwards.

Kavita was picked partly for its native iOS client (Komic) that downloads
text EPUB *and* syncs progress back. That client was later dropped (paid tier),
and progress now goes through kosync instead (below). CWA remains a sensible
future addition *behind* Kavita as an ingest layer over the same directory,
with reading unchanged.

## Progress sync: kosync, not Kavita's KOReader endpoint (added 2026-12-07)

The reader is **Readest** (open source, App Store). It speaks no Kavita API,
only two open protocols: **OPDS** to fetch files and **KOSync** (KOReader's
sync protocol) for position. Kavita implements both, but its KOSync endpoint
is **lossy**, so position sync goes to a dedicated server.

**What was wrong with Kavita's endpoint** (Kavita 0.9.1.4, seen in its debug
log on 2026-12-07). KOSync positions are XPointers into the EPUB. Kavita does
not store them; it converts each into its own *page + scroll element* model:

| Readest sent | Kavita converted it to | Stored? |
|---|---|---|
| `…/div[617]/text()[1].103` (element + character offset) | page 5, scroll `div[617]` | yes |
| `…/div[641]` (element only, most updates) | page 5, scroll **`div[617]`**, the previous one | **no** |

It then answers every pull with the last position it *did* accept, rebuilt as
`div[617].0`. Result: every device lands a few paragraphs behind, "Ask on
conflict" gets *close*, and "Always use latest" never moves at all.

**kosync-dotnet stores the XPointer verbatim** with a server-side timestamp
(read in its `SyncController.cs`, v1.6.0), which is the contract KOSync
clients assume. Kavita keeps serving the files over OPDS; it simply no longer
sees reading position. Kavita's web reader therefore does not follow along,
which is acceptable: Readest is the only reader.

Why kosync-dotnet over the official `koreader-sync-server`: one container,
LiteDB in a single file, no Redis, and an admin API for creating accounts with
self-registration off.

**How it is set up**

- **Accounts:** `REGISTRATION_DISABLED=true`; the one reading account is made
  with the admin API (Deploy step 5). The `admin` user exists only for that API.
- **Passwords are MD5 on the wire.** That is the KOSync protocol, not this
  server. Use long random passwords that are used nowhere else, and keep the
  service LAN + tailnet only, like everything on `*.kaermorhen.fyi`.
- **Data:** `./kosync/Kosync.db` on `/data`, in the nightly PBS job. Losing it
  loses positions only, never books.
- **Runs as `jaskier`** via `user:`. The image has no PUID/PGID and defaults
  to root.
- **Port 7200 on the host**, the conventional KOSync port. The container
  listens on 8080, which on ciri is already qBittorrent's (published by
  gluetun).
- **Health:** `GET /healthcheck` → `{"state":"OK"}`. Used by the Docker
  healthcheck (busybox `wget`, Alpine runtime) and the Kuma monitor.
- **Matching is by file hash.** Each device must read the *same file*, i.e.
  downloaded from Kavita's OPDS. A side-loaded copy of the same book hashes
  differently and syncs separately.

## Where the files go

| Content | Path | In nightly PBS? |
|---|---|---|
| EPUB books | `/data/books` — scsi1 | **yes** |
| Kavita DB, covers | `./kavita` on `/data` | yes |

This is the opposite posture to the manga stack, on purpose. Manga is
re-downloadable and sits on a `backup=0` zvol; **books are hand-curated and
are not**, so they live on `/data`, which the nightly job already covers. No
new backup machinery was needed for either — which is the main reason books
are not simply dropped onto the manga zvol.

## Library mount is read-only

Kavita is a reader. Books arrive from **Shelfmark** in the
[`book-sources`](../book-sources/README.md) stack (search, request, download,
behind its own VPN), which is the one writer of `/data/books`, or by hand
(`scp`/`rsync`). Either way the lab's "reader apps mount the library
read-only" rule holds.

`create_host_path: false` on that bind is belt-and-braces here — `/data` is
the Docker data-root, so if it were missing the daemon would not be running at
all — but the habit is kept consistent across stacks.

## Gotchas

- **Folder watching must be on at BOTH levels** — Server → Settings →
  General, *and* on the Book library itself. It was off server-wide from
  install (log: `Folder watching is disabled at the server level`), which went
  unnoticed while books were added by hand followed by a manual scan.
  Shelfmark adds files without telling Kavita, so its first download
  (2026-12-07) sat on disk unindexed. Turned on 2026-12-07; healthy log line:
  `[LibraryWatcher] Watching /books`. It only reacts to changes made after it
  starts, so scan once after enabling.

- **The LinuxServer image is deliberate.** The official `jvmilazz0/kavita`
  ships no PUID/PGID and runs as root; this one takes the same `jaskier`
  (13000) identity as every other writer in the lab.
- **`/data/books` must exist and be owned 13000:13000 before the first `up`**,
  or the library scan finds nothing and the failure looks like a Kavita bug
  rather than a missing directory.
- **Kavita's stable Docker tags are three-part** (`0.9.1`) while its GitHub
  releases are four-part (`v0.9.1.4`). The LSIO tag `version-v0.9.1.4` is the
  unambiguous one and is what is pinned.

## Deploy

### Kavita (first install)

```sh
# from the repo checkout
rsync -av configs/ciri/books/ lab-ciri:/data/stacks/books/
ssh lab-ciri 'cd /data/stacks/books && cp .env.example .env && chmod 600 .env'
ssh lab-ciri 'cd /data/stacks/books && docker compose up -d'
```

Prerequisites, both owned by `jaskier`:

```sh
mkdir -p /data/stacks/books/kavita
sudo chown -R 13000:13000 /data/stacks/books/kavita
sudo install -d -o 13000 -g 13000 /data/books
```

First visit to `:5000` creates the admin account. Then add a library of type
**Book** pointing at `/books`.

### kosync (added 2026-12-07)

The stack already exists, so `.env` is **edited, not replaced**.

**1. Files and data dir** (from the repo checkout, then on ciri):

```sh
rsync -av configs/ciri/books/ lab-ciri:/data/stacks/books/
# on ciri
sudo install -d -o 13000 -g 13000 /data/stacks/books/kosync
```

**2. `.env`:** append two lines to `/data/stacks/books/.env` (still `chmod 600`):

```sh
KOSYNC_ADMIN_PASSWORD=<openssl rand -hex 24>
KOSYNC_TRUSTED_PROXIES=<LAN_PREFIX>.102
```

**3. Start kosync only.** Kavita is unchanged and must not be recreated:

```sh
cd /data/stacks/books
docker compose config -q
docker compose pull kosync
docker compose up -d kosync
docker compose ps kosync                    # healthy after ~20 s
curl -s http://localhost:7200/healthcheck   # {"state":"OK"}
ls -ln kosync/                               # Kosync.db owned by 13000
```

**4. Caddy and DNS.** On LXC 102, add the `@progress` block from
[`configs/geralt/proxy/Caddyfile`](../../geralt/proxy/Caddyfile), validate and
reload as in [the proxy README](../../geralt/proxy/README.md). Append
`<LAN_PREFIX>.102 progress.kaermorhen.fyi` to pihole-1 `dns.hosts` and force
nebula-sync (same procedure as
[proposal 016](../../../docs/proposals/016-maintainerr.md)). Then, from the
Mac: `curl -s https://progress.kaermorhen.fyi/healthcheck`.

**5. Create the reading account** (from the Mac). `<KOSYNC_USER>` is a
placeholder: replace it with a plain lowercase name you choose (e.g.
`reader`) and record it in `secrets.local.yaml`. Typed literally inside the
quoted JSON, zsh passes it through and creates a user named
`<KOSYNC_USER>` (happened 2026-12-07; delete with
`DELETE /manage/users?username=%3CKOSYNC_USER%3E`). The admin API wants the MD5
of the admin password in a header; `read -s` keeps both passwords out of shell
history:

```sh
read -rs "ADMIN?kosync admin password: "; echo
read -rs "READER?new reading-account password: "; echo
curl -s -X POST https://progress.kaermorhen.fyi/manage/users \
  -H "x-auth-user: admin" -H "x-auth-key: $(md5 -qs "$ADMIN")" \
  -H "Content-Type: application/json" \
  -d "{\"username\":\"<KOSYNC_USER>\",\"password\":\"$READER\"}"
# → {"message":"User created successfully"}
unset ADMIN READER
```

Generate the reading password with `openssl rand -hex 24` as well. The
server hashes passwords as **ASCII** (`Utility.HashPassword`), so a password
with non-ASCII characters would hash differently from what Readest sends and
never log in. Hex also keeps the JSON body above safe from quoting. Store both
passwords in Vaultwarden.

**6. Readest**, on the iPhone **and** the iPad: in the KOReader sync settings,
replace the Kavita URL with `https://progress.kaermorhen.fyi`, log in as
`<KOSYNC_USER>`, and set the strategy to **Ask on conflict** for the test.
The OPDS catalogue stays pointed at Kavita.

**7. Verify:**

| # | Step | Pass |
|---|---|---|
| V1 | Read a few pages on the iPhone, open the same book on the iPad | iPad lands on the **same page**, not a few paragraphs back |
| V2 | Reverse direction (iPad → iPhone) | same |
| V3 | iPad in airplane mode, read on, reconnect, open on iPhone | iPhone moves forward |
| V4 | Switch both devices to **Always use latest**, repeat V1 | moves silently, no prompt |
| V5 | `GET /manage/users/documents?username=<KOSYNC_USER>` with the admin headers | one document hash, latest device and timestamp |
| V6 | `docker logs kosync` | `Received progress update … from device [...]` per page turn, no `Unauthenticated` warnings |

**8. Afterwards:** add the Kuma monitor (see
[uptime-kuma.md](../../../docs/uptime-kuma.md)), recreate Homepage and dash
for the new tiles, and scp the live `compose.yaml` and Caddyfile back into
the repo (mirror rule).

**Rollback:** point Readest back at Kavita's URL and
`docker compose stop kosync`. Nothing else depends on it.

## Clients

**Readest** (App Store, open source) on iPhone and iPad: OPDS catalogue
`https://books.kaermorhen.fyi/api/opds/<KAVITA_API_KEY>`, KOReader sync
`https://progress.kaermorhen.fyi`.

OPDS set up as used (2026-12-07): in Readest's OPDS settings, pick Kavita's
**All Books** feed rather than the default **On Deck**, which lists only
books in progress, so new Shelfmark downloads never show up there. With the
catalogue's auto-sync on, refreshing Readest's home screen pulls new Kavita
books into the library. End to end: Shelfmark request → `/data/books` →
Kavita folder watch + scan → refresh Readest. Both URLs need HTTPS on iOS. The Kavita API
key in the OPDS URL is a credential: keep it out of tracked files and
screenshots. Or read in a browser at `books.kaermorhen.fyi`.

Rejected 2026-12-07: **Komic** (offline + sync are a paid tier), **Sutra**
(almost no reviews, and the few are bad). Panels cannot read text EPUB, only
image-based "comic EPUB". Earlier comparison in proposal 011 §6.
