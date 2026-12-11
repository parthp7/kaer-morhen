#!/usr/bin/env bash
# disk-keepawake.sh — stop a USB dock's firmware from spinning its disk down.
#
# Why this exists
#   The PiBOX single-bay docks (ASMedia bridges 174c:225c and 174c:1153) put
#   the disk into STANDBY after ~2.5–6.5 min with no commands from the host.
#   It is the bridge firmware, not Linux and not the drive: measured
#   2026-12-06/07 with `hdparm -S 0` on one drive and not the other, both slept
#   in the same minute (proposal 019 §5). A Jellyfin/NFS disk that sleeps after
#   a few idle minutes spins up dozens of times a day, and every spin-up is a
#   ~10 s stall that an NFS client sees as a hung server.
#
#   Any command resets the bridge timer; a 4 KiB O_DIRECT read is the one that
#   is guaranteed to reach the device (it bypasses the page cache) and was
#   proven over ~24 h of burn-in to hold the disk awake at a 60 s interval.
#
# Why a loop and not a systemd timer
#   The safety margin is 60 s against a timer that may be as short as 2.5 min.
#   A timer adds up to AccuracySec (default 1 min) of slack per firing, which
#   eats most of that margin; a sleep loop does not drift.
#
# Usage
#   disk-keepawake.sh <SERIAL> [INTERVAL_SECONDS]
#     SERIAL   — the disk serial as it appears in /dev/disk/by-id/ata-*_<SERIAL>
#                (the ata- path is the DRIVE's serial; usb-* paths carry the
#                dock's serial and change if docks are swapped)
#     INTERVAL — seconds between reads, default 60, must be 10..120
#
#   Normally run by disk-keepawake@<SERIAL>.service.
#
# Behaviour
#   - Absent disk (dock off, re-enumerating) is not an error: the loop waits
#     and logs once on each present/absent transition, not every minute.
#   - Read-only. Never writes to the disk.

set -euo pipefail

usage() { echo "usage: $0 <SERIAL> [INTERVAL_SECONDS]" >&2; exit 2; }

[[ $# -ge 1 && $# -le 2 ]] || usage
serial="$1"
interval="${2:-60}"

[[ "$serial" =~ ^[A-Za-z0-9_-]+$ ]] || { echo "invalid serial: $serial" >&2; exit 2; }
if ! [[ "$interval" =~ ^[0-9]+$ ]] || (( interval < 10 || interval > 120 )); then
  echo "interval must be 10..120 s, got: $interval" >&2; exit 2
fi

resolve() {
  # Whole-disk ata- link only; never a -partN link.
  local m
  for m in /dev/disk/by-id/ata-*_"$serial"; do
    [[ -e "$m" ]] && { printf '%s\n' "$m"; return 0; }
  done
  return 1
}

state=unknown
while true; do
  if dev=$(resolve); then
    if dd if="$dev" of=/dev/null bs=4096 count=1 iflag=direct status=none 2>/dev/null; then
      [[ "$state" == present ]] || echo "keepawake: $serial present ($dev), reading every ${interval}s"
      state=present
    else
      [[ "$state" == readfail ]] || echo "keepawake: $serial read FAILED on $dev (will keep retrying)" >&2
      state=readfail
    fi
  else
    [[ "$state" == absent ]] || echo "keepawake: $serial not present, waiting"
    state=absent
  fi
  sleep "$interval"
done
