#!/usr/bin/env bash
# collect-storage.sh — `storage-scan` on every host at once, for the Storage page.
# Usage: collect-storage.sh <host-alias>...
# Writes /results/storage-scan-<host>.json per host. A host that fails keeps its
# previous file and is marked in storage-status.json, which is written LAST: the
# dash collector rebuilds the page when that file changes, so it never sees half a round.
set -euo pipefail
[[ $# -ge 1 ]] || { echo "usage: $0 host..." >&2; exit 2; }
R=${RESULTS_DIR:-/results}
exec 9>"$R/.storage-scan.lock"
flock -n 9 || { echo "a storage scan is already running" >&2; exit 75; }

scan() {   # one host; prints its status entry
  local h=$1 out="$R/storage-scan-$1.json" tmp="$R/.storage-scan-$1.tmp" err="$R/.storage-scan-$1.err" msg
  if ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=15 "$h" storage-scan > "$tmp" 2> "$err" \
     && jq -e '.schema == 1 and (.trees | length > 0)' "$tmp" >/dev/null 2>&1; then
    chmod 644 "$tmp"; mv -f "$tmp" "$out"
    jq -c --arg h "$h" '{key:$h, value:{ok:true, error:null, seconds:.seconds}}' "$out"
  else
    msg=$(tail -n 1 "$err" | cut -c1-160)
    jq -nc --arg h "$h" --arg e "${msg:-no usable output}" '{key:$h, value:{ok:false, error:$e}}'
  fi
  rm -f "$tmp" "$err"
}

parts=$(mktemp -d); trap 'rm -rf "$parts"' EXIT
for h in "$@"; do scan "$h" > "$parts/$h" & done
wait
cat "$parts"/* | jq -s '{updated:(now|todate), hosts:from_entries}' > "$R/storage-status.json.tmp"
mv -f "$R/storage-status.json.tmp" "$R/storage-status.json"
jq -r '.hosts | to_entries[] | "\(.key): " + (if .value.ok then "ok, \(.value.seconds) s" else "FAILED: \(.value.error)" end)' "$R/storage-status.json"
jq -e '[.hosts[].ok] | all' "$R/storage-status.json" >/dev/null
