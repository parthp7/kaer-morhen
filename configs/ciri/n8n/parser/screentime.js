// screentime.js — turn one "Screen Time Snapshot" Shortcut body into respawn's
// ingest payload (POST /api/ingest/screentime, contract in proposal 017).
//
// Pure functions, no I/O, no n8n globals. Embedded verbatim into the n8n Code
// node by the workflow builder and run against parser/fixtures/ by
// parser/run-screentime-fixtures.js. Edit it here only.
//
// Input (Format 1), as the Shortcut produces it:
//
//   Format: 1
//   Kind: Snapshot                      snapshot | final, any case
//   Date: 2026-12-02                    the day the numbers belong to
//   Sent: 2026-12-02T14:00:05+05:30     when the phone took it (offset required)
//   App: Reddit = 7225                  seconds; the name ends at the LAST " = "
//   Web: http://qimanga.com = 304       reduced to the host name
//
// Contract:
//   parseSnapshot(text) -> { status, payload?, warnings, reason?, raw }
//     status 'ok'      payload is ready to POST. `warnings` lists entry lines
//                      that were dropped (bad duration, unknown line type…):
//                      post anyway, but alert — one odd line must not block
//                      the whole day.
//     status 'reject'  the header is wrong or this is not a snapshot at all.
//                      Nothing is postable; alert with the raw text.
//
// Design rules:
//   - headers are strict, entries are tolerant: a bad header makes the whole
//     message meaningless, a bad entry only loses that one line;
//   - never invent numbers: decimals are rounded, grouping commas removed,
//     but anything ambiguous ("7.224,5") is dropped with a warning;
//   - do not merge, filter or rename entries: duplicates, bundle-id names and
//     system processes go through as-is. Judging them is respawn's job.

'use strict';

const SOURCE = 'iphone-shortcut';
const MAX_SECONDS = 86400;
const MAX_ENTRIES = 500;
const MAX_NAME = 120;
const HEADERS = ['format', 'kind', 'date', 'sent'];

// "7225", "7,225", "1,23,456", "7225.4", "7,224.582" -> integer seconds, or null.
function parseSeconds(s) {
  const m = String(s).trim().match(/^(\d{1,3}(?:,\d{2,3})+|\d+)(?:\.(\d+))?$/);
  if (!m) return null;
  const n = Math.round(Number(`${m[1].replace(/,/g, '')}.${m[2] || '0'}`));
  return Number.isSafeInteger(n) ? n : null;
}

// A real calendar day in YYYY-MM-DD, or null. (Date.UTC rolls 11-31 into 12-01,
// so round-trip it.)
function parseDay(s) {
  const m = String(s).trim().match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return null;
  const d = new Date(Date.UTC(+m[1], +m[2] - 1, +m[3]));
  if (d.getUTCFullYear() !== +m[1] || d.getUTCMonth() !== +m[2] - 1 || d.getUTCDate() !== +m[3]) return null;
  return m[0];
}

// RFC 3339 with an explicit offset. "+0530" is normalised to "+05:30";
// a missing offset is refused rather than guessed.
function parseSent(s) {
  const m = String(s).trim().match(
    /^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2}:\d{2})(\.\d+)?(Z|[+-]\d{2}:?\d{2})$/,
  );
  if (!m || !parseDay(m[1])) return null;
  let off = m[4];
  if (off !== 'Z' && !off.includes(':')) off = `${off.slice(0, 3)}:${off.slice(3)}`;
  const out = `${m[1]}T${m[2]}${m[3] || ''}${off}`;
  return Number.isNaN(Date.parse(out)) ? null : out;
}

// "http://www.Example.com/path" or "example.com" -> "example.com", or null.
// Plain string work on purpose: n8n's Code-node sandbox has no `URL` global
// (found in the 2026-12-03 e2e run — every website line was dropped), and the
// fixture runner now executes this file in a bare vm context to keep it so.
function parseDomain(s) {
  let v = String(s).trim().toLowerCase();
  if (!v) return null;
  v = v.replace(/^[a-z][a-z0-9+.-]*:\/\//, ''); // scheme
  v = v.replace(/^[^@/?#]*@/, '');               // user:pass@
  v = v.split(/[/?#]/)[0];                       // path, query, fragment
  v = v.replace(/:\d+$/, '').replace(/\.$/, '').replace(/^www\./, '');
  return /^[a-z0-9-]+(\.[a-z0-9-]+)+$/.test(v) ? v : null;
}

function reject(reason, raw, warnings = []) {
  return { status: 'reject', reason, warnings, raw };
}

function parseSnapshot(text) {
  const raw = String(text == null ? '' : text);
  const lines = raw.replace(/\r\n?/g, '\n').split('\n').map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return reject('empty body', raw);

  // ---- headers: the first four lines, each exactly once
  const head = {};
  let i = 0;
  for (; i < lines.length; i += 1) {
    const m = lines[i].match(/^([A-Za-z]+):\s*(.*)$/);
    if (!m || !HEADERS.includes(m[1].toLowerCase())) break;
    const key = m[1].toLowerCase();
    if (key in head) return reject(`duplicate header "${m[1]}"`, raw);
    head[key] = m[2].trim();
  }
  if (!Object.keys(head).length) return reject('not a Screen Time snapshot (no headers)', raw);
  for (const h of HEADERS) if (!(h in head)) return reject(`missing header "${h}"`, raw);
  if (head.format !== '1') return reject(`unsupported Format "${head.format}"`, raw);

  const kind = head.kind.toLowerCase();
  if (kind !== 'snapshot' && kind !== 'final') return reject(`bad Kind "${head.kind}"`, raw);
  const date = parseDay(head.date);
  if (!date) return reject(`bad Date "${head.date}"`, raw);
  const sentAt = parseSent(head.sent);
  if (!sentAt) return reject(`bad Sent "${head.sent}" (needs a time-zone offset)`, raw);

  // ---- entries: tolerant, one warning per dropped line
  const apps = [];
  const websites = [];
  const warnings = [];
  for (const line of lines.slice(i)) {
    // greedy (.+) makes the name end at the LAST " = "
    const m = line.match(/^(App|Web):\s*(.+)\s=\s*(\S+)$/i);
    if (!m) { warnings.push(`unrecognised line: ${line}`); continue; }
    const seconds = parseSeconds(m[3]);
    if (seconds === null || seconds > MAX_SECONDS) {
      warnings.push(`bad duration "${m[3]}": ${line}`);
      continue;
    }
    if (m[1].toLowerCase() === 'app') {
      const name = m[2].trim();
      if (!name || name.length > MAX_NAME) { warnings.push(`bad app name: ${line}`); continue; }
      apps.push({ name, seconds });
    } else {
      const domain = parseDomain(m[2]);
      if (!domain) { warnings.push(`bad website: ${line}`); continue; }
      websites.push({ domain, seconds });
    }
  }
  if (apps.length > MAX_ENTRIES || websites.length > MAX_ENTRIES) {
    return reject(`too many entries (${apps.length} apps, ${websites.length} websites; max ${MAX_ENTRIES})`, raw, warnings);
  }

  return {
    status: 'ok',
    payload: { date, sent_at: sentAt, kind, source: SOURCE, apps, websites },
    warnings,
    raw,
  };
}

const api = { parseSnapshot, parseSeconds, parseDay, parseSent, parseDomain };
if (typeof module !== 'undefined' && module.exports) module.exports = api;
