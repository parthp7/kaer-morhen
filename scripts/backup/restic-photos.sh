#!/usr/bin/env bash
# restic-photos.sh — restic backup of the Immich photos dataset (originals +
# in-app DB dumps) from geralt to the repo on yennefer.
#   Source: $SOURCE, default /steel/photos; /meteorite/photos since proposal 019.
#   Repo:   $RESTIC_REPOSITORY; drive B's `archive` partition since proposal 019.
#   Books:  $BOOKS_SOURCE (optional, e.g. /steel/books) — a second snapshot in
#           the same repo, tag `books`. Hand-curated EPUBs, not re-downloadable;
#           they left ciri's /data (PBS) for steel in proposal 019.
#
# Usage:  restic-photos.sh backup   # daily: backup + retention (forget --prune)
#         restic-photos.sh check    # monthly: verify 10% of repo data end-to-end
# Not usually run by hand — driven by restic-photos.timer /
# restic-photos-check.timer (systemd, runs as root on geralt).
#
# Deploy:   install -m 0755 restic-photos.sh /usr/local/bin/
# Requires: /etc/restic-photos.env  (RESTIC_REPOSITORY, RESTIC_PASSWORD_FILE,
#             optional SOURCE, BOOKS_SOURCE, KUMA_PUSH_URL — see
#             restic-photos.env.example)
#           /etc/restic-photos.pass (chmod 600; copy lives in password manager —
#             losing it means losing the backups)
#           /etc/ntfy.topic         (chmod 600; failure alerts, same file
#             smartd-ntfy.sh uses)
#           restic + batch SSH root@yennefer (repo transport)
set -euo pipefail

MODE="${1:?usage: restic-photos.sh backup|check}"
SOURCE="${SOURCE:-/steel/photos}"
BOOKS_SOURCE="${BOOKS_SOURCE:-}"

notify_fail() {
  local topic
  topic="$(cat /etc/ntfy.topic 2>/dev/null)" || return 0
  curl -fsS --max-time 15 \
    -H "Title: restic photos ${MODE} FAILED on $(hostname -s)" \
    -H "Priority: high" \
    -d "journalctl -u restic-photos* for detail" \
    "https://ntfy.sh/${topic}" >/dev/null || true
}
trap notify_fail ERR

case "$MODE" in
  backup)
    restic backup --tag immich "$SOURCE"
    if [[ -n "$BOOKS_SOURCE" ]]; then
      restic backup --tag books "$BOOKS_SOURCE"
    fi
    # --group-by host,tags (not the default host,paths): the source path moved
    # (proposal 019), and per-path groups would keep the old path's last
    # snapshots forever. Grouped by tag, old and new age out as one history.
    restic forget --group-by host,tags --keep-daily 7 --keep-weekly 4 --keep-monthly 6 --prune
    # Dead-man switch: Kuma alerts if this ping stops arriving — catches a
    # silently-disabled timer, which a failure-only alert never would.
    # KUMA_PUSH_URL must address Kuma by IP, never by hostname: geralt resolves
    # via the router by design (docs/dns.md), and the router does not serve
    # kaermorhen.internal records — those live only in Pi-hole. A hostname here
    # fails on every single run (it did, for 14 days).
    # --retry: one dropped push is one missed heartbeat, and Kuma cannot tell
    # that apart from the backup never having run.
    if [[ -n "${KUMA_PUSH_URL:-}" ]]; then
      if ! curl -fsS --max-time 15 --retry 2 --retry-delay 3 --retry-connrefused \
             "${KUMA_PUSH_URL}" >/dev/null; then
        # Not fatal — the backup itself succeeded and must not be reported as
        # failed. But it has to be loud in the journal: as a bare `|| true` this
        # failed unnoticed from 2026-07-16 to 2026-07-30.
        echo "restic-photos: Kuma push failed — backup OK, heartbeat lost" >&2
      fi
    fi
    ;;
  check)
    # Reads + re-hashes a rotating 10% of repo pack data: bit-rot detection
    # for a repo sitting on plain ext4 (yennefer has no ZFS by design).
    restic check --read-data-subset=10%
    ;;
  *)
    echo "unknown mode: ${MODE}" >&2
    exit 2
    ;;
esac
