#!/usr/bin/env bash
# smoke.sh — black-box contract test for the screentime-inbox Worker.
#
# Usage:
#   BASE_URL=http://localhost:8787 PUSH_TOKEN=... PULL_TOKEN=... test/smoke.sh
#   BASE_URL=https://ingest.kaermorhen.fyi PUSH_TOKEN=... PULL_TOKEN=... test/smoke.sh
#
# Required env: BASE_URL, PUSH_TOKEN, PULL_TOKEN. Needs curl and jq.
#
# Safe to re-run: the one row it pushes is acked (deleted) again before it
# exits, and its body starts with "SMOKE-TEST" so the n8n parser rejects it if
# n8n happens to pull it first (you'd get one ntfy alert, nothing else).
set -euo pipefail

: "${BASE_URL:?set BASE_URL}"
: "${PUSH_TOKEN:?set PUSH_TOKEN}"
: "${PULL_TOKEN:?set PULL_TOKEN}"
command -v jq >/dev/null || { echo "jq is required" >&2; exit 2; }

pass=0
fail=0
LAST_BODY=""
STATUS=""

# req METHOD PATH TOKEN [curl args...] -> sets STATUS and LAST_BODY.
# Called directly (never inside $(...)) so the globals reach this shell.
req() {
  local method=$1 path=$2 token=$3
  shift 3
  local args=(-sS -X "$method" -w $'\n%{http_code}')
  if [[ -n "$token" ]]; then args+=(-H "Authorization: Bearer ${token}"); fi
  local out
  out=$(curl "${args[@]}" "$@" "${BASE_URL}${path}")
  LAST_BODY=${out%$'\n'*}
  STATUS=${out##*$'\n'}
}

check() {
  local name=$1 want=$2 got=$3
  if [[ "$got" == "$want" ]]; then
    pass=$((pass + 1)); printf 'PASS  %-48s %s\n' "$name" "$got"
  else
    fail=$((fail + 1)); printf 'FAIL  %-48s want %s got %s  %s\n' "$name" "$want" "$got" "$LAST_BODY"
  fi
}

req GET /health ''
check "health is public" 200 "$STATUS"
req GET /nope ''
check "unknown path" 404 "$STATUS"
req POST /push '' --data-binary 'x'
check "push: no token" 401 "$STATUS"
req POST /push 'wrong' --data-binary 'x'
check "push: wrong token" 401 "$STATUS"
req POST /push "$PULL_TOKEN" --data-binary 'x'
check "push: PULL token is not enough" 401 "$STATUS"
req GET /pull "$PUSH_TOKEN"
check "pull: PUSH token cannot read" 401 "$STATUS"
req GET /push "$PUSH_TOKEN"
check "push: wrong method" 405 "$STATUS"
req POST /push "$PUSH_TOKEN" --data-binary ''
check "push: empty body" 400 "$STATUS"
big=$(head -c 66560 /dev/zero | tr '\0' 'a')
req POST /push "$PUSH_TOKEN" --data-binary "$big"
check "push: 65 KB body" 413 "$STATUS"
req POST /ack "$PULL_TOKEN" --data-binary 'nope'
check "ack: not JSON" 400 "$STATUS"
req POST /ack "$PULL_TOKEN" --data-binary '{"ids":["1"]}'
check "ack: bad ids" 400 "$STATUS"

body="SMOKE-TEST $(date -u +%Y-%m-%dT%H:%M:%SZ)"
req POST /push "$PUSH_TOKEN" --data-binary "$body"
check "push: valid" 201 "$STATUS"
id=$(jq -r '.id' <<<"$LAST_BODY")

req GET '/pull?limit=100' "$PULL_TOKEN"
check "pull: valid" 200 "$STATUS"
seen=$(jq --argjson id "$id" --arg body "$body" '[.rows[] | select(.id == $id and .body == $body)] | length' <<<"$LAST_BODY")
check "pull: row is there, body intact"  1 "$seen"

req POST /ack "$PULL_TOKEN" --data-binary "{\"ids\":[${id}]}"
check "ack: valid" 200 "$STATUS"
check "ack: deleted exactly 1"           1 "$(jq -r '.deleted' <<<"$LAST_BODY")"
req POST /ack "$PULL_TOKEN" --data-binary "{\"ids\":[${id}]}"
check "ack: again is harmless" 200 "$STATUS"
check "ack: second time deletes 0"       0 "$(jq -r '.deleted' <<<"$LAST_BODY")"

req GET '/pull?limit=100' "$PULL_TOKEN" >/dev/null
check "pull: row is gone after ack"      0 "$(jq --argjson id "$id" '[.rows[] | select(.id == $id)] | length' <<<"$LAST_BODY")"

echo
echo "${pass} passed, ${fail} failed"
[[ $fail -eq 0 ]]
