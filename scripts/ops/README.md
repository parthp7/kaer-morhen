# scripts/ops — read-only collectors behind the dashboard's forced-command key

Host-side half of [proposal 008](../../docs/proposals/008-lab-dashboard.md) §6.
OliveTin (in the `homepage` stack on ciri) runs `ssh <host> <word>` with one
dedicated key; on the target that key is bound to `ops-dispatch.sh` as a
forced command, so the *only* thing the key can do is run one of these
scripts, with no arguments. Every script prints exactly one JSON object.

| Script | Installed on | Word | Does |
|---|---|---|---|
| `ops-dispatch.sh` | geralt, yennefer, ciri → `/usr/local/sbin/` | — | matches `SSH_ORIGINAL_COMMAND` against the whitelist, `exec`s the script, refuses everything else (exit 126) |
| `updates-report.sh` | all three → `/usr/local/lib/ops/` | `updates` | `apt-get update` + count of `apt list --upgradable`; on PVE nodes also inside every running LXC via `pct exec` |
| `media-df.sh` | ciri only | `media-df` | `findmnt` must say `nfs4` (autofs = not mounted), then a 2049 probe of the server, then `df` of `/mnt/media`; emits `state` = `ok` / `unreachable` / `unmounted` |

Deploy and the `authorized_keys` lines: proposal 008 Phase B2. Only ciri needs
`jq` (for the qBit and media scripts); `updates-report.sh` is deliberately
jq-free because the PVE nodes don't ship it. On ciri the key
runs `sudo -n ops-dispatch.sh "$SSH_ORIGINAL_COMMAND"` (sudo strips the
variable, so the word travels as `$1`); on the PVE nodes the key sits on root
and the dispatcher reads the variable directly. Requirements:
`jq` on ciri only (for `media-df.sh`). All scripts pass `shellcheck`.

**Removed 2026-12-10: `qbit-move-progress.sh` (word `qbit-move`).**

- **It never showed real progress.** It read its percentage from the torrent
  name, but 11 of 12 live torrents had a different folder name, so the tile
  read 0 %. Even with the right path it would read ~99 %: qBittorrent creates
  the destination at full size before copying into it.
- **It loaded the very disk it was watching.** A `du` on a file being written
  over NFS forces that file's pending writes to flush, and a run hit OliveTin's
  60 s timeout. Its `du` is also what piled up 47 `D`-state processes during the
  [NFS client hang](../../docs/storage.md).
- **It's no longer needed.** [Proposal 020](../../docs/proposals/020-quality-gates.md)
  capped grab sizes, so moves now take minutes.

**Read-only by design.** `apt-get update` refreshes package lists (the same
step the weekly maintenance pass runs) and nothing else is written anywhere.
