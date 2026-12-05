#!/usr/bin/env node
// run-screentime-fixtures.js — run parser/screentime.js over the fixture files
// and compare against each block's `expect:` line. Exit 1 on any mismatch.
//
// Usage:
//   node parser/run-screentime-fixtures.js            # fixtures/screentime.txt + fixtures/private/screentime-*.txt
//   node parser/run-screentime-fixtures.js some.txt   # just that file
//
// Fixture format: blocks separated by a line "----" (bodies can't use blank
// lines as separators: a blank line inside a body is legal input). The first
// line of a block is the expectation:
//
//   expect: <status> [key=value ...]
//     status   ok | reject
//     keys     kind date sent_at apps websites warnings reason
//              app_seconds web_seconds   (sums over all entries)
//              first_app first_web       ("name=seconds" / "domain=seconds")
//              app.<N> web.<N>           (the Nth entry, 0-based, same form)
//     quote values with spaces: reason="missing header \"date\""  (no \" — use
//     a distinctive substring instead: reason matches by substring)

'use strict';

const fs = require('fs');
const path = require('path');
const vm = require('vm');

// Load the parser into a bare vm context — only the ECMAScript built-ins, no
// Node globals (URL, Buffer, process, require…). That is closer to n8n's
// Code-node sandbox than plain `require`: on 2026-12-03 the parser passed
// every fixture under Node yet dropped every website line inside n8n, because
// it used `new URL()`. A parser that reaches for a Node global now fails here.
function loadParser() {
  const sandbox = { module: { exports: {} } };
  vm.createContext(sandbox);
  vm.runInContext(fs.readFileSync(path.join(__dirname, 'screentime.js'), 'utf8'), sandbox, { filename: 'screentime.js' });
  return sandbox.module.exports;
}
const { parseSnapshot } = loadParser();

function loadBlocks(file) {
  const text = fs.readFileSync(file, 'utf8').replace(/\r\n?/g, '\n');
  const blocks = [];
  for (const chunk of text.split(/^----$/m)) {
    const lines = chunk.split('\n');
    while (lines.length && (lines[0].trim() === '' || lines[0].startsWith('#'))) lines.shift();
    if (!lines.length) continue;
    const m = lines[0].match(/^expect:\s*(\S+)\s*(.*)$/);
    if (!m) throw new Error(`${file}: block must start with "expect:" — got: ${lines[0]}`);
    const want = { status: m[1] };
    const kvRe = /([A-Za-z_][\w.]*)=(?:"([^"]*)"|(\S*))/g;
    let kv;
    while ((kv = kvRe.exec(m[2])) !== null) want[kv[1]] = kv[2] !== undefined ? kv[2] : kv[3];
    // drop trailing blank lines so the body ends where the author ended it
    const body = lines.slice(1);
    while (body.length && body[body.length - 1].trim() === '') body.pop();
    blocks.push({ want, raw: body.join('\n') });
  }
  return blocks;
}

function run(block) {
  const res = parseSnapshot(block.raw);
  const p = res.payload || { apps: [], websites: [] };
  const got = {
    status: res.status,
    reason: res.reason || '',
    kind: p.kind, date: p.date, sent_at: p.sent_at,
    apps: p.apps.length, websites: p.websites.length,
    warnings: res.warnings.length,
    app_seconds: p.apps.reduce((a, e) => a + e.seconds, 0),
    web_seconds: p.websites.reduce((a, e) => a + e.seconds, 0),
    first_app: p.apps[0] ? `${p.apps[0].name}=${p.apps[0].seconds}` : '',
    first_web: p.websites[0] ? `${p.websites[0].domain}=${p.websites[0].seconds}` : '',
  };
  const diffs = [];
  for (const [k, v] of Object.entries(block.want)) {
    let g;
    const idx = k.match(/^(app|web)\.(\d+)$/);
    if (idx) {
      const e = (idx[1] === 'app' ? p.apps : p.websites)[Number(idx[2])];
      g = e ? `${e.name || e.domain}=${e.seconds}` : '';
    } else {
      g = got[k] == null ? '' : String(got[k]);
    }
    const ok = k === 'reason' ? g.includes(v) : g === String(v);
    if (!ok) diffs.push(`${k}: want ${JSON.stringify(v)} got ${JSON.stringify(g)}`);
  }
  // Invariants, not per-fixture expectations: what respawn would 400 on.
  if (res.status === 'ok') {
    for (const e of [...p.apps, ...p.websites]) {
      if (!Number.isInteger(e.seconds) || e.seconds < 0 || e.seconds > 86400) diffs.push(`invariant: bad seconds ${e.seconds}`);
    }
    if (p.source !== 'iphone-shortcut') diffs.push('invariant: source');
  }
  return { got, diffs, res };
}

function main() {
  const here = __dirname;
  let files = process.argv.slice(2);
  if (!files.length) {
    files = [path.join(here, 'fixtures', 'screentime.txt')];
    const priv = path.join(here, 'fixtures', 'private');
    if (fs.existsSync(priv)) {
      for (const f of fs.readdirSync(priv).sort()) {
        if (f.startsWith('screentime') && f.endsWith('.txt')) files.push(path.join(priv, f));
      }
    }
  }
  let total = 0;
  let failed = 0;
  for (const file of files) {
    for (const block of loadBlocks(file)) {
      total += 1;
      const r = run(block);
      if (r.diffs.length) failed += 1;
      const g = r.got;
      const summary = g.status === 'ok'
        ? `ok ${g.kind} ${g.date} ${g.sent_at} apps=${g.apps} web=${g.websites} warn=${g.warnings}`
        : `reject (${g.reason})`;
      console.log(`${r.diffs.length ? 'FAIL' : 'PASS'}  ${summary}`);
      for (const d of r.diffs) console.log(`      ! ${d}`);
    }
  }
  console.log(`\n${total - failed}/${total} fixtures passed${failed ? ` — ${failed} FAILED` : ''}`);
  process.exit(failed ? 1 : 0);
}

main();
