# Proposal 017 — iPhone Screen Time → respawn, via a Cloudflare inbox

Status: phases 1–4 **built and verified live 2026-12-03** (first real snapshot +
final stored by respawn on ciri via n8n); phase 5 (Kuma heartbeat, phone
automations) pending.
Depends on proposal 018 (respawn on ciri).

## 1. The requirement

From the 2026-12-02 session: get iPhone Screen Time into the lab as a
datapoint, **without screenshots**, updated hourly so respawn (sidequests) can
track and judge the day — and keep working when Tailscale or the lab is flaky.
Private: no Gmail hop for this data.

## 2. Options considered (and why this one)

| Option | Verdict |
|---|---|
| Mac reads synced Biome `App.InFocus` (nichtlegacy/screentime) | Fallback only: needs the Mac awake + Full Disk Access; iCloud sync lags |
| Shortcuts "App opened/closed" automations | No "any app" trigger; misses totals |
| Own iOS app on DeviceActivity | Report extension is sandboxed from the network; thresholds unreliable on iOS 26.2/26.3 |
| iOS 26.4 `activityData(filteredBy:)` export API | EU-only for customers |
| **Shortcuts "Get App & Website Activity" (iOS 26)** | **Chosen** — per-app/per-site seconds for any day, no Mac |
| Transport: Gmail relay (like 010) | Rejected for privacy |
| Transport: Tailscale Funnel → n8n | Most private, but opens the lab's first inbound path (vs proposal 003) and has no queue |
| **Transport: Cloudflare Worker + D1 inbox, n8n pulls** | **Chosen** — real queue, lab stays outbound-only; cost: Cloudflare holds bodies for minutes |

## 3. Architecture

```
iPhone Shortcut "Screen Time Snapshot"          Cloudflare (edge)                 ciri (VM 150)
  hourly 06–23, 01, 02 (snapshot)          POST /push ──► Worker ──► D1 inbox
  00:05 (final, yesterday)                  PUSH token                 ▲   │
                                                          GET /pull ───┘   │ n8n, every 5 min
                                                          POST /ack  ◄─────┤ "Screen Time -> respawn"
                                                                           ▼
                                                     parse → POST http://respawn:8080/api/ingest/screentime
                                                     ntfy on rejects/warnings · Kuma push on success
```

Two ideas carry the design:

- **Cumulative snapshots.** Every body holds the whole day so far, so a lost
  send is replaced by the next one; only hourly resolution is lost, never a
  total. The `final` re-send of yesterday closes the last hour.
- **At-least-once.** `/pull` never deletes, only `/ack` does. Every consumer
  step is idempotent (respawn keys on `date + sent_at + kind`).

## 4. Pieces (each has its own README)

| Piece | Where | State |
|---|---|---|
| Shortcut + automations | iPhone — [shortcut/screentime.md](../../configs/ciri/n8n/shortcut/screentime.md) | shortcut built, posting; automations pending |
| Worker + D1 | [configs/cloudflare/screentime-inbox](../../configs/cloudflare/screentime-inbox/README.md) | **live** 2026-12-03, `ingest.kaermorhen.fyi`, D1 APAC |
| Parser | `configs/ciri/n8n/parser/screentime.js` + `run-screentime-fixtures.js` | 23/23 fixtures, run in a bare vm (no Node globals) |
| Workflow | `configs/ciri/n8n/workflows/build-screentime-workflow.js` → `screentime-to-respawn.json` | e2e-tested 2026-12-03, deploy pending |
| respawn ingest | proposal 018 | **live** on ciri :8082, on `n8n_n8n_net` |

### Body format (Format 1)

```
Format: 1
Kind: Snapshot                       snapshot | final, any case (iOS capitalises)
Date: 2026-12-02                     the day the numbers belong to
Sent: 2026-12-03T00:13:29+05:30      when the phone measured (offset required)
App: Reddit = 7225                   integer seconds; name ends at the LAST " = "
Web: http://qimanga.com = 304        reduced to the host
```

Headers strict (bad → reject + ntfy), entries tolerant (bad line dropped +
ntfy, rest posted). Duplicates, bundle-id names (`com.amazon.Amazon`) and
system processes (`InCallService`, `EyeReliefUI`) pass through — judging them
is respawn's job. Website seconds overlap app seconds: never sum them.

### Ack rules (the workflow's Classify node)

| respawn / parser | Ack? | Alert |
|---|---|---|
| 2xx (`applied` / `stored` / `duplicate`) | yes | only if the parser dropped lines |
| parser reject | yes | yes, with the raw body |
| 400 / 413 and other payload-level 4xx | yes | yes |
| **401 / 403 / 404** — configuration (token, ingest off, URL) | **no** — row stays until fixed | yes, every run |
| 5xx, 408, 429, network error | **no** — row stays, retried in 5 min | no (Kuma covers long outages) |

## 5. Verification log

- **Worker** (2026-12-03): local smoke 19/19, inbox-full 507, retention cron;
  live smoke 19/19; workers.dev and previews disabled.
- **Phone → inbox:** real snapshot (`Sent 01:00:03`, D1 `received_at`
  19:30:13Z, ~10 s) and final (`Sent 01:43:25`) rows seen in D1.
- **Parser → respawn:** both real bodies parsed and POSTed to a local respawn
  → `200 applied`. Contract test vs respawn: 38/39 first pass; the two respawn
  bugs found (size limit, calendar dates) were fixed upstream.
- **Workflow e2e on the Mac** (n8n 2.45.7, real respawn image, local Worker,
  sink for ntfy/Kuma): every row of the ack table above, plus "respawn
  down → not acked → applied on the next run" and the empty-inbox run.
  Found and fixed two bugs the fixtures could not see:
  1. n8n's Code sandbox has **no `URL` global** — every website line was
     dropped. `parseDomain` is now plain string work, and the fixture runner
     loads the parser in a bare `vm` context so this class fails in tests.
  2. The ntfy body was **form-encoded** (`{"<msg>":""}`, `+` → space). Now
     raw `text/plain`. (The HDFC workflow's ntfy node is configured the same
     way — follow-up.)

- **First live run on ciri** (2026-12-03 15:13, exec 267): respawn answered
  **401** — the n8n credential did not match respawn's token — and the first
  version of Classify **acked** it, deleting both real rows (re-sent from the
  phone; Screen Time keeps ~4 weeks, so nothing was really lost). 401/403/404
  are configuration errors, not payload errors: they now keep the row and
  alert every run. Unit-checked all 11 status cases against the generated node.
- **Live, after the fix** (15:27, manual exec 270; then scheduled exec 271 at
  15:28:34): both re-sent rows → `200 applied`; respawn's `screentime.sqlite`
  has the Dec 3 snapshot and the Dec 2 final; D1 inbox empty. The 5-minute
  schedule counts from activation, not from :00/:05.
- **Found on the way — HDFC had been dead since ciri's 2026-11-18 reboot.**
  Its IMAP trigger never re-activated; 78 transactions (Nov 18 – Dec 3) waited
  in Gmail until the user re-published it by hand today. A deliberate restart
  (15:36) brought both workflows back by themselves, so plain restarts are
  fine; the boot-time cause is open (n8n README follow-ups).

## 6. Runbook — phase 4 (n8n) and 5 (monitoring)

See [configs/ciri/n8n/README.md](../../configs/ciri/n8n/README.md#screen-time--respawn-proposal-017)
for the exact commands. In order:

1. **Kuma:** push monitor `n8n-screentime-ingest`, heartbeat **21600 s (6 h)**
   — the longest normal gap is 02:00 → 06:00 (4 h). Put its URL in
   ciri's n8n `.env` as `KUMA_PUSH_URL_SCREENTIME`.
2. **n8n stack:** scp the new `compose.yaml`; `docker compose up -d` (recreates
   the container; the HDFC IMAP trigger reconnects on start).
3. **Credentials** (UI, Header Auth, name `Authorization`):
   `screentime inbox PULL token` = `Bearer <SCREENTIME_PULL_TOKEN>`,
   `respawn ingest token` = `Bearer <SCREENTIME_INGEST_TOKEN>`.
4. **Workflow:** UI → Import from File `screentime-to-respawn.json` (never
   paste), bind the credential on *Pull inbox*, *Ack inbox* (inbox) and
   *POST respawn* (respawn), Publish. Record the workflow id and both
   credential ids in `secrets.local.yaml` for in-place redeploys.
5. **Verify:** the first run drains the rows already waiting in D1 → respawn
   `applied`, D1 empty, Kuma green; respawn's Today card shows the numbers.
6. **Phone automations** (as built 2026-12-03): snapshots hourly 06:00–23:00
   and at 01:00 and 02:00; `final` for yesterday at 00:05; nothing 02:01–06:00.

## 7. Risks and limits

- Cloudflare can read bodies while they wait (minutes). Accepted.
- A leaked PUSH token lets someone inject well-formed fake snapshots; rotate
  (Worker README → Operate) and check respawn for odd rows.
- Shortcuts can't encrypt, so there is no end-to-end protection on top of TLS.
- The phone sends only when an automation fires: a dead shortcut is silent
  except for the Kuma heartbeat going stale.
- Apple can change the action's output format; `Format: 1` lets the parser
  tell versions apart, and dropped lines alert.
