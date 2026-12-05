/**
 * screentime-inbox — a tiny store-and-forward queue on Cloudflare (proposal 017).
 *
 *   iPhone  ── POST /push (PUSH_TOKEN) ──►  this Worker  ──►  D1 table "inbox"
 *   n8n     ── GET  /pull (PULL_TOKEN) ──►  returns waiting rows, deletes nothing
 *   n8n     ── POST /ack  (PULL_TOKEN) ──►  deletes the rows n8n has finished with
 *
 * The phone and the lab never talk to each other, and the lab only makes
 * outbound requests. Delivery is at-least-once: a row survives until it is
 * acked, so the consumer must be idempotent (respawn keys on date+sent_at+kind).
 *
 * The Worker treats bodies as opaque text. Parsing and validation live in n8n
 * (configs/ciri/n8n/parser/screentime.js), where they are tested.
 */

const MAX_BODY_BYTES = 64 * 1024; // a day's snapshot is ~2-5 KB
const MAX_ROWS = 2000; // ~100 days of hourly snapshots; only spam reaches it
const RETENTION_DAYS = 30; // the phone keeps ~4 weeks, so older rows are useless
const PULL_DEFAULT = 50;
const PULL_MAX = 100;

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    try {
      switch (url.pathname) {
        case "/health":
          return request.method === "GET" ? text("ok") : methodNotAllowed("GET");
        case "/push":
          return await guarded(request, "POST", env.PUSH_TOKEN, () => push(request, env));
        case "/pull":
          return await guarded(request, "GET", env.PULL_TOKEN, () => pull(url, env));
        case "/ack":
          return await guarded(request, "POST", env.PULL_TOKEN, () => ack(request, env));
        default:
          return json({ error: "not found" }, 404);
      }
    } catch (err) {
      console.error("unhandled", err);
      return json({ error: "internal error" }, 500);
    }
  },

  // Cron trigger (wrangler.toml [triggers]): drop rows nobody collected in time.
  async scheduled(_controller, env) {
    const { meta } = await env.DB.prepare("DELETE FROM inbox WHERE received_at < ?")
      .bind(isoDaysAgo(RETENTION_DAYS))
      .run();
    console.log(`retention sweep: deleted ${meta.changes} rows older than ${RETENTION_DAYS} days`);
  },
};

// Method check, then auth, then the handler. A missing secret fails closed.
async function guarded(request, method, expectedToken, handler) {
  if (request.method !== method) return methodNotAllowed(method);
  if (!(await authorized(request, expectedToken))) return json({ error: "unauthorized" }, 401);
  return handler();
}

// Constant-time token check. Hashing both sides first gives equal-length
// buffers, which timingSafeEqual requires, and hides the token's length.
async function authorized(request, expected) {
  if (!expected) return false;
  const header = request.headers.get("Authorization") ?? "";
  const given = header.startsWith("Bearer ") ? header.slice("Bearer ".length) : "";
  const enc = new TextEncoder();
  const [a, b] = await Promise.all(
    [given, expected].map((s) => crypto.subtle.digest("SHA-256", enc.encode(s))),
  );
  return crypto.subtle.timingSafeEqual(a, b);
}

async function push(request, env) {
  const declared = Number(request.headers.get("Content-Length") ?? 0);
  if (declared > MAX_BODY_BYTES) return json({ error: "body too large" }, 413);

  const bytes = await request.arrayBuffer();
  if (bytes.byteLength > MAX_BODY_BYTES) return json({ error: "body too large" }, 413);
  if (bytes.byteLength === 0) return json({ error: "empty body" }, 400);

  let body;
  try {
    body = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return json({ error: "body is not UTF-8 text" }, 400);
  }

  const { n } = await env.DB.prepare("SELECT COUNT(*) AS n FROM inbox").first();
  if (n >= MAX_ROWS) return json({ error: "inbox full" }, 507);

  const row = await env.DB.prepare(
    "INSERT INTO inbox (received_at, body) VALUES (?, ?) RETURNING id",
  )
    .bind(new Date().toISOString(), body)
    .first();
  return json({ id: row.id }, 201);
}

// Oldest first. Nothing is deleted here: that is /ack's job.
async function pull(url, env) {
  const limit = clampInt(url.searchParams.get("limit"), PULL_DEFAULT, 1, PULL_MAX);
  const { results } = await env.DB.prepare(
    "SELECT id, received_at, body FROM inbox ORDER BY id LIMIT ?",
  )
    .bind(limit)
    .all();
  const { n } = await env.DB.prepare("SELECT COUNT(*) AS n FROM inbox").first();
  return json({ rows: results, remaining: n - results.length });
}

// Idempotent: acking an id that is already gone just counts 0 deletions.
async function ack(request, env) {
  let payload;
  try {
    payload = await request.json();
  } catch {
    return json({ error: "body is not JSON" }, 400);
  }
  const ids = payload?.ids;
  if (
    !Array.isArray(ids) ||
    ids.length === 0 ||
    ids.length > PULL_MAX ||
    !ids.every((id) => Number.isSafeInteger(id) && id > 0)
  ) {
    return json({ error: `ids must be 1-${PULL_MAX} positive integers` }, 400);
  }
  const placeholders = ids.map(() => "?").join(",");
  const { meta } = await env.DB.prepare(`DELETE FROM inbox WHERE id IN (${placeholders})`)
    .bind(...ids)
    .run();
  return json({ deleted: meta.changes });
}

// ── helpers ────────────────────────────────────────────────────────────────

function json(data, status = 200) {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store" },
  });
}

function text(body, status = 200) {
  return new Response(body, {
    status,
    headers: { "Content-Type": "text/plain", "Cache-Control": "no-store" },
  });
}

function methodNotAllowed(allow) {
  return new Response(JSON.stringify({ error: "method not allowed" }), {
    status: 405,
    headers: { "Content-Type": "application/json", Allow: allow, "Cache-Control": "no-store" },
  });
}

function clampInt(raw, fallback, min, max) {
  const n = Number.parseInt(raw ?? "", 10);
  if (Number.isNaN(n)) return fallback;
  return Math.min(max, Math.max(min, n));
}

function isoDaysAgo(days) {
  return new Date(Date.now() - days * 86_400_000).toISOString();
}
