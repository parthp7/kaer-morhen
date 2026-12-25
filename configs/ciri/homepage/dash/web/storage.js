// kaer morhen storage page — proposal 021.
// Reads data/storage-history.json (one row per scan) and data/storage.json: one tree, Lab → host → disk → volume → folder. Each
// byte sits under the disk that stores it; NFS and virtiofs views are only a
// `via` note, so nothing is counted twice. Names come from file systems, so
// they are only ever written with textContent.
"use strict";

const CATS = { lib: "Libraries", bak: "Backups", guest: "VMs and containers", sys: "System" };
const STALE_MS = 36 * 3600 * 1000;           // nightly scan + half a day
const POLL_MS = 60000, DAY = 86400000;
const GAP = 2, HEAD = 24;
const $ = (id) => document.getElementById(id);
let data = null, hist = { points: [] }, path = [], tiles = [];

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}
function button(cls, onClick) {
  const b = el("button", cls);
  b.type = "button";
  b.addEventListener("click", onClick);
  return b;
}
function bytes(n) {
  const u = ["B", "KiB", "MiB", "GiB", "TiB"];
  let i = 0;
  while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
  return `${n >= 100 || i === 0 ? Math.round(n) : n.toFixed(1)} ${u[i]}`;
}
function share(part, whole) {
  const p = whole ? (100 * part) / whole : 0;
  return p > 0 && p < 1 ? "<1%" : `${Math.round(p)}%`;
}

// ---- tree -------------------------------------------------------------------

// Walk names from the root. Stops at the first name that no longer exists, so
// an old bookmark opens the nearest surviving parent.
function walk(names) {
  const chain = [data.tree];
  for (const n of names) {
    const next = (chain[chain.length - 1].c || []).find((x) => x.n === n);
    if (!next) break;
    chain.push(next);
  }
  return chain;
}
const catOf = (chain) => chain.reduce((c, n) => n.cat || c, null);
const sum = (list) => list.reduce((t, x) => t + x.s, 0);

function hasCat(node) { return !!node.cat || (!node.inner && (node.c || []).some(hasCat)); }
function byCat(node, inherited, out) {
  const cat = node.cat || inherited;
  const split = node.inner ? [] : (node.c || []).filter(hasCat);
  split.forEach((k) => byCat(k, cat, out));
  const own = node.s - sum(split);
  if (own > 0) out[cat || "sys"] = (out[cat || "sys"] || 0) + own;
  return out;
}

function go(names, scroll) {
  const hash = names.map(encodeURIComponent).join("/");
  if (location.hash.slice(1) === hash) renderExplorer();
  else location.hash = hash;
  if (scroll) $("explorer").scrollIntoView({ block: "start" });
}
function readHash() {
  let names = [];
  try { names = location.hash.slice(1).split("/").filter(Boolean).map(decodeURIComponent); } catch (e) { /* malformed link: start at the top */ }
  path = walk(names).slice(1).map((n) => n.n);
}

// ---- summary, findings, disks ------------------------------------------------

function segments(bar, node) {
  const cats = byCat(node, null, {});
  bar.replaceChildren();
  for (const k of Object.keys(CATS)) {
    if (!cats[k]) continue;
    const s = el("span", `cat-${k}`);
    s.style.width = `${(100 * cats[k]) / node.cap}%`;
    bar.append(s);
  }
  bar.append(el("span", "cat-free"));
  const free = node.cap - node.s;
  bar.setAttribute("role", "img");
  bar.setAttribute("aria-label", [...Object.keys(CATS).filter((k) => cats[k]).map((k) => `${CATS[k]} ${bytes(cats[k])}`), `Free ${bytes(free)}`].join(", "));
  return { cats, free };
}

function renderTotal() {
  const t = data.tree;
  $("total-used").textContent = bytes(t.s);
  $("total-cap").textContent = `used of ${bytes(t.cap)} across ${t.c.reduce((n, h) => n + h.c.length, 0)} disks`;
  const { cats, free } = segments($("total-bar"), t);
  const item = (cls, name, size) => {
    const li = el("li");
    li.append(el("span", `key cat-${cls}`), el("span", null, name), el("span", "muted", bytes(size)));
    return li;
  };
  $("legend").replaceChildren(...Object.keys(CATS).map((k) => item(k, CATS[k], cats[k] || 0)), item("free", "Free", free));
}

function renderFindings() {
  const list = data.findings || [];
  $("find-section").hidden = !list.length;
  $("findings").replaceChildren(...list.map((f) => {
    const b = button("finding", () => go(f.path, true));
    const t = el("span", "finding-text");
    t.append(el("b", null, f.title), el("span", "muted small", f.text));
    b.append(el("span", `dot ${f.level === "warn" ? "lvl-warn" : "lvl-none"}`), t, el("span", "mono small", bytes(f.size)));
    return b;
  }));
}

function renderDisks() {
  $("disks").replaceChildren(...data.tree.c.flatMap((h) => h.c.map((d) => {
    const b = button("card disk", () => go([h.n, d.n], true));
    const top = el("span", "disk-top");
    top.append(el("b", null, d.n), el("span", "muted small", h.n));
    const bar = el("span", "seg");
    segments(bar, d);
    const foot = el("span", "disk-top small");
    foot.append(el("span", "mono", `${bytes(d.s)} / ${bytes(d.cap)}`), el("span", "muted", `${share(d.s, d.cap)} used`));
    b.append(top, el("span", "muted small", `${d.model} · ${d.media}`), bar, foot);
    return b;
  })));
}

// ---- treemap ----------------------------------------------------------------

// Squarified layout (Bruls, Huizing, van Wijk): items sorted large → small.
function squarify(items, x, y, w, h) {
  const out = [], total = sum(items);
  if (!total || w <= 0 || h <= 0) return out;
  const scale = (w * h) / total;
  let rest = items.filter((i) => i.s > 0).map((i) => ({ i, a: i.s * scale }));
  const worst = (row, side) => {
    const s = row.reduce((t, r) => t + r.a, 0);
    return Math.max((side * side * row[0].a) / (s * s), (s * s) / (side * side * row[row.length - 1].a));
  };
  while (rest.length) {
    const side = Math.min(w, h);
    let n = 1;
    while (n < rest.length && worst(rest.slice(0, n + 1), side) <= worst(rest.slice(0, n), side)) n++;
    const row = rest.slice(0, n), thick = row.reduce((t, r) => t + r.a, 0) / side;
    let pos = 0;
    for (const r of row) {
      const len = r.a / thick;
      out.push(w >= h ? { item: r.i, x, y: y + pos, w: thick, h: len } : { item: r.i, x: x + pos, y, w: len, h: thick });
      pos += len;
    }
    if (w >= h) { x += thick; w -= thick; } else { y += thick; h -= thick; }
    rest = rest.slice(n);
  }
  return out;
}

const bigFirst = (list) => [...list].sort((a, b) => b.s - a.s);

function addCell(r, node, names, cat, nested, whole) {
  const w = r.w - GAP, h = r.h - GAP;
  if (w < 2 || h < 2) return;
  const drill = !!node.c;
  const c = drill ? button("cell", () => go(names)) : el("div", "cell");
  c.classList.add(`cat-${cat || "sys"}`);
  if (nested) c.classList.add("parent");
  Object.assign(c.style, { left: `${r.x}px`, top: `${r.y}px`, width: `${w}px`, height: `${h}px` });
  if (w > 54 && h > 24) {
    c.classList.add("labelled");
    c.append(el("span", null, node.n));
    if (nested) c.firstChild.append(" ", el("span", "cell-size", bytes(node.s)));
    else if (h > 42) c.append(el("span", "cell-size", bytes(node.s)));
  }
  if (drill) c.setAttribute("aria-label", `${node.n}, ${bytes(node.s)}`);
  if (names.length > path.length + 1) c.tabIndex = -1;     // the table is the keyboard route
  c.addEventListener("pointermove", (e) => showTip(e.clientX, e.clientY, node, whole));
  c.addEventListener("pointerleave", hideTip);
  c.addEventListener("focus", () => { const b = c.getBoundingClientRect(); showTip(b.left + 12, b.top + 12, node, whole); });
  c.addEventListener("blur", hideTip);
  const top = names[path.length];
  c.addEventListener("pointerenter", () => mark(top, true));
  c.addEventListener("pointerleave", () => mark(top, false));
  $("map").append(c);
  tiles.push({ top, el: c, first: names.length === path.length + 1 });
}

function mark(name, on) {
  document.querySelectorAll("#rows tr").forEach((tr) => tr.classList.toggle("hot", on && tr.dataset.name === name));
}
function markTile(name, on) {
  tiles.forEach((t) => { if (t.first) t.el.classList.toggle("hot", on && t.top === name); });
}

function showTip(x, y, node, whole) {
  putTip(x, y, [el("b", null, bytes(node.s)), el("span", null, node.n), el("div", "muted", `${share(node.s, whole)} of this view`)]);
}
function putTip(x, y, content) {
  const t = $("tip");
  t.replaceChildren(...content);
  t.hidden = false;
  const r = t.getBoundingClientRect();
  t.style.left = `${Math.max(8, Math.min(x + 14, innerWidth - r.width - 8))}px`;
  t.style.top = `${y + 14 + r.height > innerHeight ? y - r.height - 10 : y + 14}px`;
}
function hideTip() { $("tip").hidden = true; }

function renderExplorer() {
  hideTip();
  const chain = walk(path), node = chain[chain.length - 1], cat = catOf(chain);
  const free = node.cap && $("show-free").checked ? Math.max(0, node.cap - node.s) : 0;
  const kids = bigFirst(node.c || []);
  const items = free ? bigFirst([...kids, { n: "Free", s: free, free: true }]) : kids;
  const whole = sum(items);

  $("crumbs").replaceChildren(...chain.flatMap((n, i) => {
    const b = button("", () => go(path.slice(0, i)));
    b.textContent = n.n;
    if (i === chain.length - 1) b.setAttribute("aria-current", "location");
    return i ? [el("span", null, "/"), b] : [b];
  }));

  const facts = [`${bytes(node.s)} on disk`];
  if (node.cap) facts.push(`${bytes(node.cap)} ${node.k === "volume" || node.k === "LXC" ? "maximum" : "capacity"}`);
  if (node.k && !["host", "lab", "disk", "rest"].includes(node.k)) facts.push(node.k);
  if (node.via) facts.push(node.via);
  $("here").replaceChildren(el("p", null, facts.join(" · ")));
  if (node.note) $("here").append(el("p", "muted small", node.note));

  const map = $("map");
  map.replaceChildren();
  tiles = [];
  if (!items.length) map.append(el("div", "empty", "Nothing larger than 50 MiB to break down here."));
  for (const r of squarify(items, 0, 0, map.clientWidth + GAP, map.clientHeight + GAP)) {
    const k = r.item, kc = k.free ? "free" : k.cat || cat;
    const nested = !!k.c && r.w > 90 && r.h > 70;
    addCell(r, k, [...path, k.n], kc, nested, whole);
    if (!nested) continue;
    for (const s of squarify(bigFirst(k.c), r.x + 4, r.y + HEAD, r.w - GAP - 6, r.h - GAP - HEAD - 2)) {
      addCell(s, s.item, [...path, k.n, s.item.n], s.item.cat || kc, false, sum(k.c));
    }
  }

  $("rows").replaceChildren(...items.map((k) => {
    const tr = el("tr"), name = el("div", "name");
    tr.dataset.name = k.n;
    const mixed = !k.cat && !cat && !k.free;
    if (!mixed) name.append(el("span", `key cat-${k.free ? "free" : k.cat || cat}`));
    if (k.c) { const b = button("", () => go([...path, k.n])); b.textContent = k.n; name.append(b); }
    else name.append(el("span", null, k.n));
    const td = el("td");
    td.append(name);
    if (k.note && !k.c) td.append(el("div", "muted small", k.note));
    tr.append(td, el("td", "num", bytes(k.s)), el("td", "num", share(k.s, whole)));
    tr.addEventListener("pointerenter", () => markTile(k.n, true));
    tr.addEventListener("pointerleave", () => markTile(k.n, false));
    return tr;
  }));
}

// ---- growth -------------------------------------------------------------------

const signed = (n) => (Math.abs(n) < 2 ** 20 ? "no change" : `${n > 0 ? "+" : "\u2212"}${bytes(Math.abs(n))}`);
const day = (t, time) => new Date(t).toLocaleString("en-GB", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", ...(time ? { hour: "2-digit", minute: "2-digit" } : {}) });

function disksByKey() {
  return new Map(data.tree.c.flatMap((h) => h.c.map((d) => [d.key, { host: h.n, name: d.n }])));
}

// Folders that moved between two scans. A parent whose change is really one
// child's change is dropped, so the list names the folder that matters.
function folderChanges(a, b, scope) {
  const both = (p) => [a, b].every((x) => x.hosts.includes(p[0]) && (!p.some((n) => n.includes("(VM ")) || x.hosts.includes("ciri")));
  const all = [];
  for (const key of new Set([...Object.keys(a.dirs || {}), ...Object.keys(b.dirs || {})])) {
    const p = key.split("\t");
    if (!both(p) || (scope && (p[0] !== scope.host || p[1] !== scope.name))) continue;
    const was = a.dirs[key], is = b.dirs[key], diff = (is || 0) - (was || 0);
    if (Math.abs(diff) >= 10 * 2 ** 20) all.push({ key, p, was, is, diff });
  }
  // A folder that came or went as a whole speaks for everything inside it.
  const whole = all.filter((x) => (x.was == null) !== (x.is == null));
  const list = all.filter((x) => !whole.some((y) => x.key.startsWith(`${y.key}\t`) && (x.is == null) === (y.is == null) && (x.was == null) === (y.was == null)));
  const explained = (x) => list.some((y) => y.key.startsWith(`${x.key}\t`) && y.diff * x.diff > 0 && Math.abs(y.diff) >= 0.9 * Math.abs(x.diff));
  return list.filter((x) => !explained(x)).sort((x, y) => Math.abs(y.diff) - Math.abs(x.diff)).slice(0, 12);
}

function svg(tag, attrs, text) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
  if (text != null) e.textContent = text;
  return e;
}

function drawTrend(pts) {
  const box = $("g-plot"), W = box.clientWidth, H = box.clientHeight, L = 76, R = 14, T = 10, B = 26;
  const xs = pts.map((p) => p.x), ys = pts.map((p) => p.y);
  // At least 2% of the value tall, so a few MiB never looks like a cliff.
  const mid = (Math.max(...ys) + Math.min(...ys)) / 2, span = Math.max(Math.max(...ys) - Math.min(...ys), mid * 0.02, 2 ** 20);
  // Round steps in the unit the labels use, so ticks read 1.21, 1.22, not 1.211, 1.221.
  const big = 1024 ** Math.floor(Math.log(mid + span / 2) / Math.log(1024)), raw = span / big / 3, mag = 10 ** Math.floor(Math.log10(raw));
  const step = big * mag * [1, 2, 5, 10].find((m) => m * mag >= raw);
  const lo = Math.max(0, Math.floor((mid - span / 2) / step) * step), hi = Math.max(lo + step, Math.ceil((mid + span / 2) / step) * step);
  const X = (x) => L + ((x - xs[0]) / (xs[xs.length - 1] - xs[0])) * (W - L - R), Y = (y) => T + (1 - (y - lo) / (hi - lo)) * (H - T - B);
  const places = Math.min(4, Math.max(0, Math.ceil(-Math.log10(step / big) - 1e-9)));
  const name = ["B", "KiB", "MiB", "GiB", "TiB"][Math.round(Math.log(big) / Math.log(1024))];
  const s = svg("svg", { role: "img", "aria-label": `Used space from ${bytes(ys[0])} to ${bytes(ys[ys.length - 1])}` });
  for (let v = lo; v <= hi + step / 2; v += step) {
    s.append(svg("line", { x1: L, x2: W - R, y1: Y(v), y2: Y(v), class: "g-grid" }), svg("text", { x: L - 8, y: Y(v) + 4, "text-anchor": "end" }, `${(v / big).toFixed(places)} ${name}`));
  }
  const sameDay = xs[xs.length - 1] - xs[0] < 2 * DAY;
  s.append(svg("text", { x: L, y: H - 6 }, day(xs[0], sameDay)), svg("text", { x: W - R, y: H - 6, "text-anchor": "end" }, day(xs[xs.length - 1], sameDay)));
  s.append(svg("path", { d: pts.map((p, i) => `${i ? "L" : "M"}${X(p.x)},${Y(p.y)}`).join(""), class: "g-line" }));
  const cross = svg("line", { y1: T, y2: H - B, class: "g-cross", visibility: "hidden" }), dot = svg("circle", { r: 5, class: "g-dot" });
  const place = (p) => { dot.setAttribute("cx", X(p.x)); dot.setAttribute("cy", Y(p.y)); };
  place(pts[pts.length - 1]);
  s.append(cross, dot);
  s.addEventListener("pointermove", (e) => {
    const at = e.clientX - box.getBoundingClientRect().left;
    const p = pts.reduce((a, b) => (Math.abs(X(b.x) - at) < Math.abs(X(a.x) - at) ? b : a));
    place(p);
    for (const k of ["x1", "x2"]) cross.setAttribute(k, X(p.x));
    cross.setAttribute("visibility", "visible");
    putTip(e.clientX, e.clientY, [el("b", null, bytes(p.y)), el("span", "muted", day(p.x, true))]);
  });
  s.addEventListener("pointerleave", () => { place(pts[pts.length - 1]); cross.setAttribute("visibility", "hidden"); hideTip(); });
  box.replaceChildren(s);
}

function renderGrowth() {
  const names = disksByKey(), pick = $("g-disk"), chosen = pick.value;
  pick.replaceChildren(...[["", "All disks"], ...[...names].map(([k, d]) => [k, `${d.name} (${d.host})`])].map(([v, t]) => { const o = el("option", null, t); o.value = v; return o; }));
  pick.value = names.has(chosen) ? chosen : "";
  const key = pick.value, days = Number($("g-period").value);
  const value = (p) => (key ? (p.disks || {})[key] : p.total);
  const pts = (hist.points || []).filter((p) => value(p) != null).map((p) => ({ x: Date.parse(p.t), y: value(p), p }));
  const note = (text) => { const tr = el("tr"), td = el("td", "none", text); td.colSpan = 3; tr.append(td); $("g-rows").replaceChildren(tr); };
  if (pts.length < 2) {
    $("g-head").textContent = pts.length ? `First scan: ${day(pts[0].x, true)}.` : "No scans recorded yet.";
    $("g-plot").replaceChildren(el("div", "empty", "Growth shows up after the second scan."));
    note("Nothing to compare yet.");
    return;
  }
  const last = pts[pts.length - 1], wanted = last.x - days * DAY;
  let from = pts.length - 2;
  if (days) { from = 0; while (from + 1 < pts.length - 1 && pts[from + 1].x <= wanted) from++; }
  const first = pts[from], short = days && first.x > wanted + DAY / 2;
  $("g-head").textContent = `${signed(last.y - first.y)} since ${day(first.x, true)}${short ? " (the oldest scan so far)" : ""}`;
  drawTrend(pts.slice(from));
  if (!first.p.dirs || !last.p.dirs) return note("Folder figures are kept for 100 days.");
  const rows = folderChanges(first.p, last.p, key ? names.get(key) : null);
  if (!rows.length) return note("No folder of 1 GiB or more changed by 10 MiB.");
  $("g-rows").replaceChildren(...rows.map((r) => {
    const tr = el("tr"), td = el("td"), name = el("div", "name"), b = button("", () => go(r.p, true));
    b.textContent = r.p[r.p.length - 1];
    name.append(b);
    td.append(name, el("div", "muted small", r.p.slice(0, -1).join(" / ")));
    // Below 1 GiB a folder isn't tracked, so the missing side is a limit, not a zero.
    if (r.was == null) td.append(el("div", "muted small", "New, or was under 1 GiB"));
    if (r.is == null) td.append(el("div", "muted small", "Removed, or now under 1 GiB"));
    tr.append(td, el("td", "num", r.is == null ? "< 1 GiB" : bytes(r.is)), el("td", "num", `${r.was == null || r.is == null ? "≈ " : ""}${signed(r.diff)}`));
    return tr;
  }));
}

// ---- data and chrome ----------------------------------------------------------

function renderStatus() {
  const age = Date.now() - Date.parse(data.generated);
  const failed = Object.entries(data.hosts || {}).filter(([, h]) => !h.ok).map(([n]) => n);
  const when = new Date(data.generated).toLocaleString("en-GB", { timeZone: "Asia/Kolkata", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
  const msg = [];
  if (failed.length) msg.push(`The last scan failed on ${failed.join(", ")}. Showing its previous figures.`);
  if (age > STALE_MS) msg.push(`These figures are from ${when}. The nightly scan has not run since.`);
  $("banner").hidden = !msg.length;
  $("banner").textContent = msg.join(" ");
  $("summary").className = `pill ${failed.length || (age > STALE_MS) ? "lvl-warn" : "lvl-good"}`;
  $("summary").lastElementChild.textContent = `scanned ${when}`;
}

function initTheme() {
  const b = $("theme-toggle"), root = document.documentElement;
  const label = () => b.setAttribute("aria-label", root.dataset.theme === "dark" ? "Switch to light mode" : "Switch to dark mode");
  label();
  b.addEventListener("click", () => {
    root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
    try { localStorage.setItem("dash-theme", root.dataset.theme); } catch (e) { /* private mode: session only */ }
    label();
  });
}

async function getJSON(url) {
  const r = await fetch(url, { cache: "no-store", credentials: "same-origin" });
  // session over (14 days, or the password changed): back here after logging in
  if (r.status === 401) location.replace("/login?next=" + encodeURIComponent(location.pathname));
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

// Redraws only when a new scan has landed, so the view never jumps while reading.
async function load() {
  let next;
  try {
    next = await getJSON("data/storage.json");
    if (next.schema !== 1) throw new Error(`unknown schema ${next.schema}`);
  } catch (e) {
    $("banner").hidden = false;
    $("banner").textContent = `Can't load the storage scan (${e.message}).${data ? " Showing what was last loaded." : ""}`;
    if (!data) $("summary").lastElementChild.textContent = "no data";
    return;
  }
  const fresh = !data || data.generated !== next.generated;
  if (fresh) {
    data = next;
    try { hist = await getJSON("data/storage-history.json"); } catch (e) { hist = { points: [] }; }
  }
  renderStatus();
  if (!fresh) return;
  renderTotal(); renderFindings(); renderDisks(); renderGrowth();
  readHash(); renderExplorer();
}

async function init() {
  initTheme();
  await load();
  window.addEventListener("hashchange", () => { if (data) { readHash(); renderExplorer(); } });
  $("show-free").addEventListener("change", () => { if (data) renderExplorer(); });
  for (const id of ["g-period", "g-disk"]) $(id).addEventListener("change", () => { if (data) renderGrowth(); });
  let w = innerWidth;
  window.addEventListener("resize", () => { if (data && innerWidth !== w) { w = innerWidth; renderGrowth(); renderExplorer(); } });
  setInterval(() => { if (!document.hidden) load(); }, POLL_MS);
  document.addEventListener("visibilitychange", () => { if (!document.hidden) load(); });
}

init();
