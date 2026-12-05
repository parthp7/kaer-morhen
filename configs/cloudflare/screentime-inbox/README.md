# screentime-inbox — Cloudflare Worker + D1 queue

The middle hop of the Screen Time pipeline (proposal 017): the iPhone pushes
Screen Time snapshots here, and n8n on ciri pulls them. The phone and the lab
never connect to each other, so a flaky Tailscale or a down lab loses nothing.

```
iPhone ── POST /push (PUSH token) ──►  Worker (Cloudflare edge)  ──►  D1 "inbox"
n8n    ── GET  /pull (PULL token) ──►  waiting rows, oldest first, NOT deleted
n8n    ── POST /ack  (PULL token) ──►  deletes the rows n8n has finished with
```

Nothing here runs in the lab. The Worker runs in Cloudflare's data centres
(the one nearest the caller); D1 is Cloudflare's SQLite, created with the
`apac` location hint. `ingest.kaermorhen.fyi` is a Workers **Custom Domain**:
Cloudflare owns its DNS record and certificate, and it resolves to Cloudflare,
never to the lab.

## API

| Endpoint | Auth | Request | Response |
|---|---|---|---|
| `GET /health` | none | — | `200 ok` (for a Kuma HTTP monitor) |
| `POST /push` | PUSH token | raw text body, 1 B – 64 KB, UTF-8 | `201 {"id":N}`; `413` too big; `400` empty/not UTF-8; `507` inbox full (2000 rows) |
| `GET /pull?limit=N` | PULL token | `limit` 1–100, default 50 | `200 {"rows":[{id,received_at,body}],"remaining":N}` |
| `POST /ack` | PULL token | `{"ids":[1,2,…]}`, 1–100 ids | `200 {"deleted":N}`; acking a gone id is fine (`deleted` counts 0) |

Any endpoint: `401` bad/missing token (and when the secret is unset: fails
closed), `405` wrong method, `404` unknown path. Every response is
`Cache-Control: no-store`.

**Design rules, and why**

- **At-least-once.** `/pull` never deletes; only `/ack` does. A consumer crash
  between the two leaves the rows for the next poll. The price: a row can be
  delivered twice, so the consumer must be idempotent (respawn keys on
  `date + sent_at + kind`).
- **Two tokens.** The phone holds PUSH (write-only), ciri holds PULL
  (read + delete). A leaked phone token can inject rows but cannot read any.
- **Opaque bodies.** The Worker stores text as-is. Parsing and validation live
  in n8n (`configs/ciri/n8n/parser/screentime.js`), where they are tested.
- **Bounded.** 64 KB per body; `/push` refuses at 2000 rows (≈100 days of
  hourly snapshots — only spam or a months-dead consumer reaches it). A daily
  cron (03:00 IST) deletes rows older than 30 days: the phone only keeps ~4
  weeks, so older rows are worthless.
- **Constant-time auth.** Both tokens are SHA-256'd and compared with
  `crypto.subtle.timingSafeEqual`.

## Files

| File | Tracked | Purpose |
|---|---|---|
| `src/index.js` | yes | the Worker |
| `migrations/0001_create_inbox.sql` | yes | D1 schema, applied with `wrangler d1 migrations apply` |
| `wrangler.toml.example` | yes | config template; `<D1_DATABASE_ID>` placeholder |
| `wrangler.toml` | **no** | the real config (real D1 id) |
| `.dev.vars` | **no** | tokens for `wrangler dev` only |
| `package.json` / `package-lock.json` | yes | pins wrangler **4.164.0** |
| `test/smoke.sh` | yes | black-box contract test, local or deployed |

Secrets `PUSH_TOKEN` / `PULL_TOKEN` live only in Cloudflare (`wrangler secret
put`) and in Vaultwarden. Placeholders: `<SCREENTIME_PUSH_TOKEN>`,
`<SCREENTIME_PULL_TOKEN>`.

## Test locally (no Cloudflare account involved)

`wrangler dev` runs the real Workers runtime (`workerd`) on the Mac with a
local SQLite standing in for D1, under `.wrangler/state/`.

```bash
cd configs/cloudflare/screentime-inbox
npm ci
sed 's/<D1_DATABASE_ID>/00000000-0000-0000-0000-000000000000/' wrangler.toml.example > wrangler.toml
printf 'PUSH_TOKEN=local-push-token\nPULL_TOKEN=local-pull-token\n' > .dev.vars
npm run migrate:local
npx wrangler dev --port 8787 --test-scheduled      # leave running; new terminal:
BASE_URL=http://127.0.0.1:8787 PUSH_TOKEN=local-push-token PULL_TOKEN=local-pull-token test/smoke.sh
curl "http://127.0.0.1:8787/__scheduled?cron=30+21+*+*+*"   # fires the retention sweep
```

Verified 2026-12-02: smoke 19/19; at 2000 rows `/push` → 507; the sweep
deleted a 62-day-old row and kept the rest.

## Deploy (run by hand, in order)

Prereqs: Cloudflare account with 2FA; `kaermorhen.fyi` is a zone in it; the
**account** has a `workers.dev` subdomain. On an account that has never used
Workers, open dashboard → Workers & Pages once first — that creates it. Without
it the deploy uploads the Worker and the Custom Domain but fails on the cron
with `You need a workers.dev subdomain in order to proceed [code: 10063]`
(hit 2026-12-03; fix was exactly that, then `npm run deploy` again). This is
account-level: `workers_dev = false` still keeps *this* Worker off it — check
Settings → Domains & Routes shows workers.dev **Disabled**.

```bash
cd configs/cloudflare/screentime-inbox
npm ci

# 1. Log in. Opens the browser for OAuth; the token is stored in
#    ~/Library/Preferences/.wrangler/config/default.toml. `npx wrangler whoami`
#    shows the account. Undo later with `npx wrangler logout`.
npx wrangler login

# 2. Create the database in Asia-Pacific. Copy the printed database_id.
npx wrangler d1 create screentime-inbox --location apac

# 3. Real config: the template plus that id (wrangler.toml is git-ignored).
cp wrangler.toml.example wrangler.toml
#    edit wrangler.toml: database_id = "<the id from step 2>"

# 4. Create the table in the real D1.
npm run migrate:remote

# 5. Deploy. Creates the Worker, the ingest.kaermorhen.fyi Custom Domain (DNS
#    record + certificate) and the cron. With no secrets yet, every
#    authenticated endpoint answers 401 — it fails closed.
npm run deploy

# 6. Two tokens. Save both in Vaultwarden FIRST, then paste each when prompted.
openssl rand -hex 32     # → PUSH token (goes on the phone)
openssl rand -hex 32     # → PULL token (goes into n8n on ciri)
npx wrangler secret put PUSH_TOKEN
npx wrangler secret put PULL_TOKEN
```

### Verify

```bash
curl -sS https://ingest.kaermorhen.fyi/health          # → ok
BASE_URL=https://ingest.kaermorhen.fyi \
PUSH_TOKEN='<SCREENTIME_PUSH_TOKEN>' PULL_TOKEN='<SCREENTIME_PULL_TOKEN>' \
  test/smoke.sh                                         # → 19 passed, 0 failed
```

The smoke test pushes one `SMOKE-TEST …` row and acks it again. Run it before
n8n is wired, or expect one "unparsed" ntfy if n8n pulls the row first.

As built 2026-12-03: D1 `screentime-inbox` in APAC, migration 0001 applied,
deployed with wrangler 4.164.0, smoke 19/19 against `ingest.kaermorhen.fyi`,
workers.dev and preview URLs disabled.

Dashboard checks: Workers & Pages → `screentime-inbox` → Settings → Domains
shows `ingest.kaermorhen.fyi`, and no `workers.dev` route; D1 →
`screentime-inbox` shows location APAC.

## Operate

- **Peek at the queue:** `npx wrangler d1 execute DB --remote --command "SELECT id, received_at, length(body) FROM inbox ORDER BY id"`
- **Logs:** dashboard → Workers → `screentime-inbox` → Logs, or `npx wrangler tail`.
- **Rotate a token:** generate, update Vaultwarden, `npx wrangler secret put
  PUSH_TOKEN` (or PULL), then update the phone Shortcut (or the n8n
  credential). The old token stops working immediately.
- **Upgrade wrangler:** bump the exact version in `package.json`, `npm install`,
  re-run the local test. Stable releases only.
- **Remove everything:** `npx wrangler delete` (Worker + domain), then
  `npx wrangler d1 delete screentime-inbox`.

## Limits worth knowing (Workers Free)

100,000 requests/day and 10 ms CPU per request for the Worker; D1 free tier
5 GB and 5 M row reads/day. This pipeline uses ~20 pushes and ~300 polls a
day. On the free plan an exceeded limit returns errors until the daily reset —
it never bills.
