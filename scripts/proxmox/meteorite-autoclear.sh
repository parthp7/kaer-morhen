#!/usr/bin/env bash
# meteorite-autoclear.sh — bring the ZFS pool on drive A (USB dock) back after
#                          the disk drops off the bus and returns.
#
# Why this exists (proposal 019 §6)
#   On a USB re-enumeration an ext4 disk errors and media-autoheal.sh remounts
#   it. A ZFS pool instead SUSPENDS (failmode=wait): all I/O to it blocks —
#   /mnt/media (movies over NFS) and /meteorite/photos (Immich via virtiofs) hang
#   — until the device is back AND someone runs `zpool clear`. Safer for the
#   data, worse for availability. This is the "someone": udev starts it when a
#   partition labelled `meteorite` (zfs_member) appears.
#
# What it does (idempotent — safe by hand, from udev, or at boot)
#   1. Serialise with flock; udev fires several adds per re-enumeration.
#   2. Pool not imported (dock was off at boot, now plugged in): `zpool import`
#      it, refresh exports, and say that ciri needs a COLD restart — virtiofsd
#      pinned an empty /meteorite/photos when VM 150 started (or the hookscript
#      refused to start it; then just `qm start 150`).
#   3. Pool imported and healthy: nothing to do.
#   4. Pool SUSPENDED / UNAVAIL / DEGRADED: `zpool clear`, wait for ONLINE,
#      `exportfs -ra`, notify.
#   5. ntfy on every action and every failure.
#
# Deliberately NOT done
#   - No scrub, no replace, no `zpool online -e` — a returning disk is the only
#     event handled; anything else is a human's call.
#   - Counting drops is media-link-health.sh's job (MEDIA_LABEL=meteorite).
#
# Deploy (geralt, as root)
#   install -m 0755 meteorite-autoclear.sh /usr/local/sbin/
#   install -m 0644 meteorite-autoclear.service /etc/systemd/system/
#   install -m 0644 99-meteorite-autoclear.rules /etc/udev/rules.d/
#   systemctl daemon-reload && udevadm control --reload
#
# Requires: zpool, flock, exportfs, curl, /etc/ntfy.topic (mode 600).
# Env overrides: POOL

set -euo pipefail

readonly POOL="${POOL:-meteorite}"
readonly LOCK="/run/meteorite-autoclear.lock"
readonly NTFY_TOPIC_FILE="/etc/ntfy.topic"
HOST="$(hostname -s)"
readonly HOST

log() { echo "meteorite-autoclear: $*"; }
err() { echo "meteorite-autoclear: $*" >&2; }

# Alerting never changes the outcome: a dead ntfy is a different fault.
notify() {
  local title=$1 prio=$2 body=$3 topic
  [[ -r "$NTFY_TOPIC_FILE" ]] || { err "no $NTFY_TOPIC_FILE — not notifying"; return 0; }
  topic=$(< "$NTFY_TOPIC_FILE"); topic=${topic//[$'\t\r\n ']/}
  [[ -n "$topic" ]] || return 0
  curl -fsS --max-time 10 --retry 2 --retry-delay 3 \
    -H "Title: $title" -H "Priority: $prio" -H "Tags: floppy_disk" \
    -d "$body" "https://ntfy.sh/${topic}" >/dev/null \
    || err "ntfy push failed (message was: $title — $body)"
}

pool_health() { zpool list -H -o health "$POOL" 2>/dev/null; }

refresh_exports() {
  exportfs -ra || { err "exportfs -ra failed"; return 1; }
}

main() {
  exec 9>"$LOCK"
  flock -n 9 || { log "another run holds $LOCK — nothing to do"; exit 0; }

  # Let the re-enumeration finish before touching the pool.
  udevadm settle --timeout=30 || true

  local health
  if ! health=$(pool_health); then
    log "$POOL is not imported — importing"
    if ! zpool import "$POOL"; then
      err "zpool import $POOL failed"
      notify "$POOL import FAILED" "urgent" \
        "Drive A's pool $POOL appeared on $HOST but 'zpool import $POOL' failed. Movies and photos are down. Check 'zpool import' output by hand."
      exit 1
    fi
    refresh_exports || true
    notify "$POOL imported" "high" \
      "Drive A's pool $POOL was not imported (dock off at boot?) and has been imported on $HOST. Movies are back over NFS. ciri needs a COLD restart for photos: 'qm shutdown 150 && qm start 150' (or 'qm start 150' if the hookscript refused to start it)."
    exit 0
  fi

  if [[ "$health" == "ONLINE" ]] && zpool status -x "$POOL" | grep -q "is healthy"; then
    log "$POOL is ONLINE and healthy — nothing to do"
    exit 0
  fi

  log "$POOL health is $health — running zpool clear"
  if ! zpool clear "$POOL"; then
    err "zpool clear $POOL failed"
    notify "$POOL clear FAILED" "urgent" \
      "Drive A's pool $POOL is $health on $HOST and 'zpool clear' failed. Movies (NFS) and photos (Immich) are blocked. Check 'zpool status -v $POOL'."
    exit 1
  fi

  local waited=0
  while (( waited < 60 )); do
    health=$(pool_health || echo UNKNOWN)
    [[ "$health" == "ONLINE" ]] && break
    sleep 2
    (( waited += 2 ))
  done

  if [[ "$health" != "ONLINE" ]]; then
    err "$POOL still $health after clear"
    notify "$POOL still $health" "urgent" \
      "'zpool clear $POOL' ran on $HOST but the pool is $health after 60 s. Check 'zpool status -v $POOL' and the dock/cable."
    exit 1
  fi

  refresh_exports || true
  log "$POOL cleared and ONLINE; exports refreshed"
  notify "$POOL recovered" "default" \
    "Drive A dropped off the USB bus on $HOST and came back; $POOL was cleared and is ONLINE, exports refreshed. NFS clients and Immich resume on their own. A repeat means the dock or cable wants checking."
}

main "$@"
