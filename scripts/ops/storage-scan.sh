#!/usr/bin/env bash
# storage-scan.sh — the `storage-scan` word of the ops key (proposal 021).
# Usage: storage-scan.sh   (root, no arguments; prints one JSON object)
# Runs storage-scan.py gently: lowest CPU and disk priority, 10 min at most,
# and only one at a time (a second request is refused, exit 75).
set -euo pipefail
exec 9>/run/lock/ops-storage-scan.lock
flock -n 9 || { echo "storage-scan: already running" >&2; exit 75; }
timeout 600 nice -n 19 ionice -c 3 python3 -I /usr/local/lib/ops/storage-scan.py
